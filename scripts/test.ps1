[CmdletBinding()]
param([switch] $Browser)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    if (Get-Command python -ErrorAction SilentlyContinue) {
        & python -m unittest discover -s tests -p 'test_*.py' -v
    } else {
        & py -3 -m unittest discover -s tests -p 'test_*.py' -v
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($Browser) {
        & node --test tests/test_squat.mjs
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        foreach ($suite in @('tests/browser.mjs', 'tests/browser_v2.mjs', 'tests/browser_food_calendar.mjs',
                             'tests/browser_meal_photos.mjs', 'tests/browser_share.mjs',
                             'tests/browser_foodvision.mjs', 'tests/browser_tutorial.mjs', 'tests/browser_squat.mjs',
                             'tests/browser_home_widgets.mjs', 'tests/browser_training_import.mjs',
                             'tests/browser_performance.mjs', 'tests/browser_exercise_motion.mjs',
                             'tests/browser_body_heatmap.mjs', 'tests/browser_training_planner.mjs')) {
            & node $suite
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
    }
} finally {
    Pop-Location
}
