# Reads sentences.txt and speaks each line with the two English voices that come with Windows, at a normal and a faster speed.
# Output: clips\S01_zira_r0.wav, S01_zira_r3.wav, S01_hazel_r0.wav, ... (the reference text is the sentence itself).
Add-Type -AssemblyName System.Speech
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = Join-Path $here 'clips'
New-Item -ItemType Directory -Force $out | Out-Null
$lines = Get-Content (Join-Path $here 'sentences.txt') | Where-Object { $_.Trim() }
$voices = @{ zira = 'Microsoft Zira Desktop'; hazel = 'Microsoft Hazel Desktop' }
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
foreach ($v in $voices.Keys) {
  $synth.SelectVoice($voices[$v])
  foreach ($rate in 0, 3) {
    $synth.Rate = $rate
    for ($i = 0; $i -lt $lines.Count; $i++) {
      $file = Join-Path $out ('S{0:D2}_{1}_r{2}.wav' -f ($i + 1), $v, $rate)
      $synth.SetOutputToWaveFile($file)
      $synth.Speak($lines[$i])
      $synth.SetOutputToNull()
    }
  }
}
"made {0} clips in {1}" -f (Get-ChildItem $out -Filter *.wav).Count, $out
