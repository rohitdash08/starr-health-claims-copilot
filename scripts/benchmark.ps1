param([Parameter(Mandatory)][string]$Pack,[ValidateSet(20,60)][int]$Count=20,
[ValidateSet('true','false')][string]$Network='true',
[switch]$Bedrock,
[ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:-]*$')][string]$Model,
[string]$InfraEnv=(Join-Path $PSScriptRoot '../../ClaimIQ-Platform/.env'),
[string]$SandboxEnv=(Join-Path $PSScriptRoot '../.env'),
[switch]$ReuseLocalModels,
[switch]$ModelCheckOnly,[switch]$KeepEnvironment,[switch]$LookupCheckOnly,
[ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_.-]*$')][string]$ModelVolume='claimiq-pilot_ollama_models')
$ErrorActionPreference='Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if ($LookupCheckOnly -and ($Model -or $Bedrock -or $ReuseLocalModels -or $ModelCheckOnly)) {
    throw 'Use -LookupCheckOnly without model options'
}
if ($Bedrock -and $Model) { throw 'Select Bedrock or Ollama, not both' }
if ($ModelCheckOnly -and !$ReuseLocalModels) { throw '-ModelCheckOnly requires -ReuseLocalModels' }
if ($ReuseLocalModels -and (!$Model -or $Bedrock)) { throw 'Reuse requires an explicit local -Model' }
if (!$ReuseLocalModels -and $PSBoundParameters.ContainsKey('ModelVolume')) {
    throw '-ModelVolume requires -ReuseLocalModels'
}
$options=@('--pack',$Pack,'--count',$Count,'--network',$Network,'--infra',$InfraEnv,'--sandbox',$SandboxEnv)
if ($Model) { $options+=@('--model',$Model) }
if ($ReuseLocalModels) { $options+=@('--volume',$ModelVolume) }
if ($ModelCheckOnly) { $options+='--probe' }
if ($LookupCheckOnly) { $options+='--lookup-only' }
if ($KeepEnvironment) { $options+='--keep' }
if ($Bedrock) { $options+='--bedrock' }
uv run --no-project --python 3.12 scripts/benchmark_run.py @options
exit $LASTEXITCODE
