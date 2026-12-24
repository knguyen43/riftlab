# Optional refresh of the factual crosswalk. Review changes before using a new snapshot.
$ErrorActionPreference='Stop'
Push-Location (Resolve-Path "$PSScriptRoot/../..")
try {
$meta = Invoke-RestMethod -UseBasicParsing 'https://openrift.app/api/v1/catalog' -UserAgent 'RiftLab-DeckResearch/1.0'
$rows = foreach ($print in $meta.printings.PSObject.Properties.Value) {
  if ($print.publicCode -match '^(OGN|OGS|SFD|UNL|VEN|RAD)-' -and $print.language -in 'en','en-US','English') {
    $c=$meta.cards.($print.cardId)
    [pscustomobject]@{code=$print.publicCode; name=$c.name; types=$c.types -join ','; supers=$c.superTypes -join ','; domains=$c.domains -join ','; tags=$c.tags -join ','; energy=$c.energy; power=$c.power; might=$c.might; bonus=$c.mightBonus; max=$c.maxCopiesOverride; extra=$c.additionalLegendCount; key=$c.slug}
  }
}
if ($rows.Count -lt 1408) { throw "Unexpected catalog response" }
$rows | Export-Csv -NoTypeInformation -LiteralPath 'research/tmp/pool_facts.csv' -Encoding utf8

    python mode_a/sim/pool_facts.py
    if ($LASTEXITCODE) { throw "Review unmatched printing identifiers" }
} finally {
    Pop-Location
}
