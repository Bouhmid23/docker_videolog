# Sauvegarde compressée de MongoDB Waykoo avec rétention locale de 14 jours
$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$EnvFile = Join-Path $RootDir ".env"
$BackupDir = Join-Path $RootDir "backups\mongo"
$RetentionDays = 14

if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        if ($_ -match '^\s*([^#][^=]*)\s*=\s*(.*)\s*$') {
            $name = $matches[1].Trim()
            $val = $matches[2].Trim()
            [Environment]::SetEnvironmentVariable($name, $val, "Process")
        }
    }
}

$MongoUser = $env:MONGO_ROOT_USER
$MongoPass = $env:MONGO_ROOT_PASSWORD
$MongoDb = if ($env:MONGO_INITDB_DATABASE) { $env:MONGO_INITDB_DATABASE } else { "videolog" }
if (-not $MongoUser -or -not $MongoPass) {
    throw "MONGO_ROOT_USER et MONGO_ROOT_PASSWORD doivent être définis dans .env"
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$Stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$OutFile = Join-Path $BackupDir "waykoo_${MongoDb}_${Stamp}.archive.gz"

cmd /c "docker exec vl-mongo mongodump --username `"$MongoUser`" --password `"$MongoPass`" --authenticationDatabase admin --db `"$MongoDb`" --archive --gzip > `"$OutFile`""
if ($LASTEXITCODE -ne 0) {
    throw "Échec de mongodump (code $LASTEXITCODE)"
}

$Cutoff = (Get-Date).AddDays(-$RetentionDays)
Get-ChildItem -Path $BackupDir -Filter "*.archive.gz" | Where-Object { $_.LastWriteTime -lt $Cutoff } | Remove-Item -Force

Write-Host "Backup créé : $OutFile"
