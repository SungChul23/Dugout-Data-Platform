# 프론트를 빌드하고 화면용 JSON과 함께 S3에 올린다. terraform apply가 끝난 뒤 실행한다.
# 사용법: .\deploy.ps1 -Web <Dugout-web 폴더> -Data <finalize_screens.py가 만든 폴더>
param([Parameter(Mandatory)][string]$Web, [Parameter(Mandatory)][string]$Data)
$ErrorActionPreference = "Stop"
function Run { & $args[0] $args[1..($args.Count - 1)]; if ($LASTEXITCODE) { throw "실패: $args" } }

$bucket = Run terraform "-chdir=$PSScriptRoot/service" output -raw site_bucket
$dist = Run terraform "-chdir=$PSScriptRoot/service" output -raw distribution_id

Push-Location $Web
try { Run npm.cmd ci; Run npm.cmd run build } finally { Pop-Location }

# 파일 이름에 해시가 붙는 assets는 오래, 나머지는 짧게 캐시한다
Run aws s3 sync "$Web/dist/assets" "s3://$bucket/assets" --cache-control "public,max-age=31536000,immutable"
Run aws s3 sync $Data "s3://$bucket/data" --cache-control "public,max-age=300"
Run aws s3 sync "$Web/dist" "s3://$bucket" --exclude "assets/*" --cache-control "public,max-age=300"
Run aws cloudfront create-invalidation --distribution-id $dist --paths "/*"
