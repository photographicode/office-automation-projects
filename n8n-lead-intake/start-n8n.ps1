# Starts n8n from this folder using the local Node 22 (n8n does not run on Node 26).
# First time only: .\start-n8n.ps1 -Setup   (imports and switches on the workflow)
param([switch]$Setup)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$env:PATH = "$here\node_modules\node\bin;$env:PATH"
$env:N8N_USER_FOLDER = $here
$env:N8N_HOST = '127.0.0.1'; $env:N8N_PORT = '5678'
$env:N8N_DIAGNOSTICS_ENABLED = 'false'; $env:N8N_VERSION_NOTIFICATIONS_ENABLED = 'false'; $env:N8N_PERSONALIZATION_ENABLED = 'false'
$env:NODE_FUNCTION_ALLOW_BUILTIN = 'fs'   # the save and report steps write files
$env:N8N_BLOCK_ENV_ACCESS_IN_NODE = 'false'
$n8n = "node_modules\n8n\bin\n8n"
if ($Setup) {
  node $n8n import:workflow --input=lead-intake.workflow.json
  $id = (node $n8n list:workflow | Select-Object -Last 1) -replace '\|.*', ''
  node $n8n update:workflow --id=$id --active=true   # import switches it off, this switches it back on
  return
}
node $n8n start
