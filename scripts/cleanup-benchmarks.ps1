param([ValidatePattern('^iqbench-[0-9a-f]{10}$')][string]$Project, [switch]$Execute, [switch]$LegacyImageTags)
$ErrorActionPreference='Stop'
$options=@()
if ($Project) { $options+=@('--project',$Project) }
if ($LegacyImageTags) { $options+='--legacy-image-tags' }
if ($Execute) { $options+='--execute' }
uv run --no-project --python 3.12 "$PSScriptRoot/benchmark_cleanup.py" @options
exit $LASTEXITCODE
