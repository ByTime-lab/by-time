[CmdletBinding()]
param([switch] $Browser, [string] $WorkerBuild)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$cache = Join-Path $root '.cache'
$tempRoot = Join-Path $cache 'test-tmp'
foreach ($directory in @($cache, $tempRoot)) {
    $info = [System.IO.Directory]::CreateDirectory($directory)
    if ($info.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
        throw "测试缓存目录不能是链接或挂载点：$directory"
    }
}
$tempVariables = @('TMP', 'TEMP', 'TMPDIR')
$previousTempPaths = @{}
foreach ($name in $tempVariables) {
    $previousTempPaths[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
Push-Location -LiteralPath $root
try {
    foreach ($name in $tempVariables) {
        [Environment]::SetEnvironmentVariable($name, $tempRoot, 'Process')
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        & python -m unittest discover -s tests -p 'test_*.py' -v
    } else {
        & py -3 -m unittest discover -s tests -p 'test_*.py' -v
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($WorkerBuild) {
        $previousLauncher = $env:BYTIME_TEST_PY_LAUNCHER
        try {
            $env:BYTIME_TEST_PY_LAUNCHER = if (Get-Command python -ErrorAction SilentlyContinue) { '0' } else { '1' }
            & node tests/agent_worker_contract.mjs $WorkerBuild
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            & node tests/agent_worker_contract.mjs $WorkerBuild --day
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally {
            [Environment]::SetEnvironmentVariable('BYTIME_TEST_PY_LAUNCHER', $previousLauncher, 'Process')
        }
    }
    if ($Browser) {
        & node --test tests/test_squat.mjs tests/diary_review.test.mjs tests/bench_review.test.mjs tests/food_privacy.test.mjs tests/diary_agent.test.mjs tests/diary_training_agent.test.mjs tests/agent_safety_review.test.mjs tests/diary_scope.test.mjs tests/diary_slots.test.mjs tests/diary_check.test.mjs tests/diary_check_security.test.mjs tests/diary_analysis_agent.test.mjs tests/diary_analysis_security.test.mjs tests/agent_owner_security.test.mjs
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        foreach ($suite in @('tests/browser.mjs', 'tests/browser_v2.mjs', 'tests/browser_food_calendar.mjs', 'tests/browser_meal_balance.mjs',
                             'tests/browser_meal_photos.mjs', 'tests/browser_local_photos.mjs', 'tests/browser_share.mjs',
                             'tests/browser_recipe_entry.mjs', 'tests/browser_companion.mjs', 'tests/browser_companion_frames.mjs',
                             'tests/browser_foodvision.mjs', 'tests/browser_tutorial.mjs', 'tests/browser_squat.mjs',
                             'tests/browser_home_widgets.mjs', 'tests/browser_local_agenda.mjs', 'tests/browser_training_import.mjs',
                             'tests/browser_workout_sets.mjs', 'tests/browser_workout_review.mjs',
                             'tests/browser_performance.mjs', 'tests/browser_exercise_motion.mjs',
                             'tests/browser_body_heatmap.mjs', 'tests/browser_activity_trends.mjs', 'tests/browser_metric_changes.mjs', 'tests/browser_training_planner.mjs', 'tests/browser_training_methods.mjs',
                             'tests/browser_next_meal.mjs', 'tests/browser_coach_loop.mjs', 'tests/browser_next_training.mjs', 'tests/browser_bench_feedback.mjs', 'tests/browser_diary_sync.mjs',
                        'tests/browser_diary_review.mjs', 'tests/browser_plate.mjs')) {
            & node $suite
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
    }
} finally {
    foreach ($name in $tempVariables) {
        if ($null -eq $previousTempPaths[$name]) {
            Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($name, $previousTempPaths[$name], 'Process')
        }
    }
    Pop-Location
}
