# Prépare les données OSRM pour la Tunisie (Geofabrik) dans .\osrm-data
$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DataDir = Join-Path $RootDir "osrm-data"
$OsrmImage = "ghcr.io/project-osrm/osrm-backend:v5.27.1"
$PbfUrl = "https://download.geofabrik.de/africa/tunisia-latest.osm.pbf"
$PbfPath = Join-Path $DataDir "tunisia-latest.osm.pbf"

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

Write-Host "[1/4] Téléchargement de tunisia-latest.osm.pbf..."
Invoke-WebRequest -Uri $PbfUrl -OutFile $PbfPath

Write-Host "[2/4] osrm-extract (profil car.lua)..."
docker run --rm -v "${DataDir}:/data" $OsrmImage osrm-extract -p /opt/car.lua /data/tunisia-latest.osm.pbf

Write-Host "[3/4] osrm-partition..."
docker run --rm -v "${DataDir}:/data" $OsrmImage osrm-partition /data/tunisia-latest.osrm

Write-Host "[4/4] osrm-customize..."
docker run --rm -v "${DataDir}:/data" $OsrmImage osrm-customize /data/tunisia-latest.osrm

Write-Host "OSRM Tunisie prêt dans $DataDir."
Write-Host "Configurer ROUTING_OSRM_BASE_URL=http://osrm-tunisia:5000 dans .env puis exécuter :"
Write-Host "  docker compose --profile osrm up -d osrm-tunisia dashboard-api"
