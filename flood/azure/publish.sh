#!/usr/bin/env bash
# Publish the flood pipeline's outputs to Azure Blob Storage and prove the COG is read
# by HTTP range request. Written for Azure Cloud Shell (az, terraform, python, curl).
#
#   bash flood/azure/publish.sh            # build, upload, range-read
#   bash flood/azure/publish.sh destroy    # tear the storage down
#
# Access model: the account has no shared keys and no anonymous access. Uploads use
# your Entra ID sign-in. Reads use a user delegation SAS that expires in one hour.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

export ARM_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
ME_OID="$(az ad signed-in-user show --query id -o tsv)"
MY_IP="$(curl -s https://api.ipify.org)"
TF="terraform -chdir=infra/flood-storage"

if [ "${1:-}" = "destroy" ]; then
  $TF destroy -auto-approve -var "allowed_ips=[\"$MY_IP\"]"
  exit 0
fi

echo "== 1. Run the pipeline (pulls FEMA NFHL live)"
[ -d .venv-flood ] || python3 -m venv .venv-flood
. .venv-flood/bin/activate
pip install --quiet -r flood/requirements.txt
if [ -f flood/data/out/floodplain_10m_cog.tif ] && [ "${RERUN:-0}" != 1 ]; then
  echo "   outputs already built this session; set RERUN=1 to pull again"
else
  (cd flood && python -m floodrisk --pull --raw data/raw/nfhl_hampden.geojson --out data/out | tail -n 25)
fi

echo "== 2. Terraform: resource group, storage account, private container"
$TF init -input=false -no-color | tail -n 2
$TF apply -auto-approve -input=false -no-color -var "allowed_ips=[\"$MY_IP\"]" | tail -n 6
ACCT="$($TF output -raw storage_account)"
CONT="$($TF output -raw container)"
SCOPE="$(az storage account show -n "$ACCT" --query id -o tsv)"

echo "== 3. Data-plane role for the signed-in user (no account keys exist)"
az role assignment create --assignee-object-id "$ME_OID" --assignee-principal-type User \
  --role "Storage Blob Data Contributor" --scope "$SCOPE" -o none 2>/dev/null || true
for i in $(seq 1 30); do
  az storage blob list --account-name "$ACCT" -c "$CONT" --auth-mode login -o none 2>/dev/null && break
  echo "   waiting for the role to propagate ($i)"; sleep 10
done

echo "== 4. Upload outputs"
az storage blob upload-batch --account-name "$ACCT" -d "$CONT" -s flood/data/out \
  --auth-mode login --overwrite -o none
az storage blob list --account-name "$ACCT" -c "$CONT" --auth-mode login \
  --query "[].{name:name, bytes:properties.contentLength}" -o table

echo "== 5. Anonymous read must fail"
URL="https://$ACCT.blob.core.windows.net/$CONT/floodplain_10m_cog.tif"
echo "   no credentials: HTTP $(curl -s -o /dev/null -w '%{http_code}' "$URL")"

echo "== 6. Range request with a one-hour user delegation SAS"
EXP="$(date -u -d '+1 hour' '+%Y-%m-%dT%H:%MZ')"
SAS="$(az storage blob generate-sas --account-name "$ACCT" -c "$CONT" -n floodplain_10m_cog.tif \
  --permissions r --expiry "$EXP" --auth-mode login --as-user -o tsv)"
SIZE="$(az storage blob show --account-name "$ACCT" -c "$CONT" -n floodplain_10m_cog.tif --auth-mode login --query properties.contentLength -o tsv)"
curl -s -D - -o /tmp/head.bin -H "Range: bytes=0-16383" "$URL?$SAS" | grep -iE "^HTTP|content-range|content-length"
echo "   file is $SIZE bytes; asked for the first 16384"

echo "== 7. Read one window through GDAL's HTTP driver and count the bytes fetched"
python - "$URL?$SAS" "$SIZE" <<'PY'
import logging, re, sys, rasterio
from rasterio.windows import Window
url, size = sys.argv[1], int(sys.argv[2])
# GDAL logs each HTTP range it fetches ("Downloading 0-16383 ..."). Sum them.
ranges = []
class Grab(logging.Handler):
    def emit(self, rec):
        m = re.search(r"Downloading (\d+)-(\d+)", rec.getMessage())
        if m: ranges.append(int(m[2]) - int(m[1]) + 1)
log = logging.getLogger("rasterio"); log.setLevel(logging.DEBUG); log.addHandler(Grab())
with rasterio.Env(CPL_DEBUG=True, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", VSI_CACHE=False):
    with rasterio.open("/vsicurl/" + url) as src:
        print(f"   opened remotely: {src.width}x{src.height}, overviews {src.overviews(1)}, blocks {src.block_shapes[0]}")
        w = src.read(1, window=Window(3500, 1500, 512, 512))
        print(f"   read one 512x512 window: {int((w == 1).sum())} floodplain cells")
print(f"   HTTP range requests: {len(ranges)}, bytes fetched: {sum(ranges):,} of {size:,} ({100*sum(ranges)/size:.1f}%)")
PY
echo "done. Tear down with: bash flood/azure/publish.sh destroy"
