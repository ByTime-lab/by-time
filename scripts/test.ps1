[CmdletBinding()]
param([switch] $Browser, [string] $WorkerBuild, [switch] $Agent)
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
            & node tests/agent_worker_contract.mjs $WorkerBuild --v3
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            & node tests/agent_worker_contract.mjs $WorkerBuild --adjust
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            & node tests/agent_worker_contract.mjs $WorkerBuild --pair
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally {
            [Environment]::SetEnvironmentVariable('BYTIME_TEST_PY_LAUNCHER', $previousLauncher, 'Process')
        }
    }
    # The existing Windows PR job calls this file with no switches.
    # Offline Python-only checks can still run without a Node installation.
    if ($Browser -or $Agent -or $env:GITHUB_ACTIONS -eq 'true') {
        $suites = @(Get-ChildItem -LiteralPath 'tests','integrations/chatgpt' -File -Filter '*.test.mjs' |
            Sort-Object FullName | Select-Object -ExpandProperty FullName)
        if (-not ($suites | Where-Object { $_ -like '*diary_analysis_agent.test.mjs' })) {
            throw '未收集到日记工具测试'
        }
        & node --test tests/test_squat.mjs @suites
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    if ($Browser) {
        foreach ($suite in @('tests/browser.mjs', 'tests/browser_v2.mjs', 'tests/browser_food_calendar.mjs', 'tests/browser_meal_balance.mjs',
                             'tests/browser_meal_photos.mjs', 'tests/browser_local_photos.mjs', 'tests/browser_share.mjs',
                             'tests/browser_recipe_entry.mjs', 'tests/browser_companion.mjs', 'tests/browser_companion_frames.mjs',
                             'tests/browser_foodvision.mjs', 'tests/browser_tutorial.mjs', 'tests/browser_squat.mjs', 'tests/browser_lift_video.mjs',
                             'tests/browser_home_widgets.mjs', 'tests/browser_local_agenda.mjs', 'tests/browser_training_import.mjs',
                             'tests/browser_workout_sets.mjs', 'tests/browser_workout_review.mjs',
                             'tests/browser_performance.mjs', 'tests/browser_exercise_motion.mjs',
                             'tests/browser_body_heatmap.mjs', 'tests/browser_activity_trends.mjs', 'tests/browser_metric_changes.mjs', 'tests/browser_training_planner.mjs', 'tests/browser_training_methods.mjs',
                             'tests/browser_next_meal.mjs', 'tests/browser_profile_targets.mjs', 'tests/browser_coach_loop.mjs',
                             'tests/browser_next_training.mjs', 'tests/browser_bench_feedback.mjs', 'tests/browser_diary_sync.mjs',
                             'tests/browser_diary_review.mjs', 'tests/browser_plate.mjs',
                             'tests/browser_meal_budget.mjs', 'tests/browser_nutrition_trace.mjs', 'tests/browser_meal_demo.mjs',
                             'tests/browser_manual_plan.mjs',
                             'tests/browser_strength_history.mjs', 'tests/browser_focus_clock.mjs', 'tests/browser_focus_receipts.mjs',
                             'tests/browser_retry_focus.mjs',
                             'tests/browser_week_agent.mjs', 'tests/browser_day_agent.mjs', 'tests/browser_day_recheck.mjs',
                             'tests/browser_agent_route.mjs', 'tests/browser_training_chat.mjs', 'tests/browser_chat_sessions.mjs',
                             'tests/browser_chat_model.mjs', 'tests/browser_chat_days.mjs', 'tests/browser_shortcuts.mjs')) {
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
