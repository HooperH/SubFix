"""Exercise generation preferences and dialog events in the Resolve Lua runtime."""

import json
import os
from pathlib import Path

import pytest

from test_normalize_length_options import run_lua  # noqa: F401


SOURCE_PATH = Path(os.environ.get("SUBFIX_TEST_GENERATE_CORE", str(
    Path(__file__).resolve().parents[1] / ".subfix_support/subfix_generate_selection_core.lua"
)))
SOURCE = SOURCE_PATH.read_text()


def section(start, end):
    return SOURCE[SOURCE.index(start):SOURCE.index(end)]


def test_complete_generate_module_compiles(run_lua):
    run_lua("assert(loadfile(" + json.dumps(str(SOURCE_PATH)) + "))")


@pytest.mark.parametrize("action", ["finish", "same_screen", "clipped", "drag", "close", "quick_confirm", "waiting", "retry"])
def test_generator_places_window_after_first_frame_and_releases_probe(run_lua, action):
    geometry = section("SUBFIX_WINDOW_GEOMETRY = SUBFIX_WINDOW_GEOMETRY or {}", "local function read_text_file(")
    run_lua("action = " + json.dumps(action) + """
        local ui_timer_handlers, timer = {}
        local ui = {Timer = function(_, opts)
            function opts:Start() self.active = true end
            function opts:Stop() self.active = false end
            timer = opts
            return timer
        end}
        local shown, started, reads, closes = false, 0, 0, 0
        local io = {popen = function()
            assert(shown)
            started = started + 1
            local bounds = action == 'same_screen' and "0,30,2560,1410" or "1500,0,1200,800"
            return {read = function() reads = reads + 1; return bounds end,
                    close = function() closes = closes + 1 end}
        end}
    """ + geometry + """
        local window = {Resize = function(self, size) self.Geometry = {0, 0, size[1], size[2]} end}
        local child = {Geometry = {0, 0, 400, 200}}
        local placement = SUBFIX_WINDOW_GEOMETRY.for_dialog()
        assert(placement.resize(window) and started == 0 and window.Geometry[3] == 440)
        if action == 'same_screen' then window.Geometry = {1057, 561, 440, 348} end
        if action == 'clipped' then window.Geometry = {1499, 100, 440, 348} end
        local initial = window.Geometry
        shown = true
        local scan = {}
        placement.start(window, function() return {child} end, scan)
        assert(started == 0 and reads == 0 and timer.active)
        local tick = assert(ui_timer_handlers[timer.ID])
        if action == 'waiting' or action == 'retry' then
            scan.request = {}
            tick()
            tick()
            assert(started == 0 and timer.active and reads == 0)
            if action == 'retry' then scan.request = nil end
        end
        if action == 'quick_confirm' or action == 'waiting' then
            placement.stop()
            tick()
            assert(not timer.active and not ui_timer_handlers[timer.ID] and started == 0)
            return
        end
        tick()
        assert(started == 1 and reads == 0 and timer.active)
        if action == 'drag' then window.Geometry = {85, 20, 440, 348} end
        if action == 'close' then placement.stop() end
        tick()
        placement.stop()
        assert(not timer.active and not ui_timer_handlers[timer.ID] and closes == 1)
        if action == 'close' then
            assert(reads == 0 and window.Geometry[1] == 0)
        elseif action == 'same_screen' then
            assert(reads == 1 and child.Geometry[1] == 1080)
            assert(window.Geometry == initial and window.Geometry[1] == 1057 and window.Geometry[2] == 561)
        else
            assert(reads == 1 and child.Geometry[1] == 1900)
            assert(window.Geometry[1] == (action == 'drag' and 85 or 1880))
            assert(placement.centered_geometry({0,0,400,200})[1] == 1900)
        end
    """)


@pytest.mark.parametrize("action", ["cancel", "changed_timeline", "changed_range", "model_center"])
def test_defer_track_access_until_confirm_and_reuse_scan_after_model_center(run_lua, action):
    flow = SOURCE.split("local function generate_selection_subtitles()", 1)[1]
    flow = flow[flow.index("    local scope, scope_err = read_generation_scope"):
                flow.index("    local selected_track_sources = collect_selected_track_sources")]
    run_lua("action = " + json.dumps(action) + """
        local project, timeline, fps, runtime_options = {}, {}, 24, {}
        local WORK_SCOPE_MODE_SELECTION, TARGET_SUBTITLE_TRACK = 'selection', 1
        local scans, dialogs, checks = 0, 0, 0
        local function read_generation_scope()
            local last = action == 'changed_range' and dialogs > 0 and 200 or 100
            return {mode = 'selection', source = 'in_out', start_frame = 0, end_frame = last}
        end
        local function collect_audio_sources_for_scope(_, scope)
            assert(scope.end_frame == 100 and dialogs == 1)
            scans = scans + 1
            return {{track_index = 7}}
        end
        local function build_audio_track_options_for_dialog(tracks) return tracks end
        local function show_audio_track_selection_dialog(tracks)
            dialogs = dialogs + 1
            assert(checks == 0)
            if action == 'cancel' then return nil end
            if dialogs == 1 then
                tracks = tracks.load(function() end)
                if action == 'model_center' then return nil, nil, nil, nil, nil, '__subfix_model_center__' end
            end
            assert(not tracks.load and tracks[1].track_index == 7)
            return tracks
        end
        local function open_model_center() return true end
        local function read_generation_target()
            if action == 'changed_timeline' then return nil, nil, 'changed timeline' end
            return project, timeline
        end
        local function ensure_subtitle_track_exists(index, target)
            assert(index == 1 and target == timeline)
            checks = checks + 1
            return {}
        end
        local ok, err = pcall(function()
    """ + flow + """
        end)
        if action == 'cancel' then
            assert(not ok and err:find('已取消') and scans == 0 and checks == 0)
        elseif action == 'changed_timeline' then
            assert(not ok and err:find('changed timeline') and scans == 1 and checks == 0)
        elseif action == 'changed_range' then
            assert(not ok and err:find('生成范围已变化') and scans == 1 and checks == 0)
        else
            assert(ok and scans == 1 and dialogs == 2 and checks == 1, err)
        end
    """)


@pytest.fixture
def dialog(run_lua, tmp_path):
    prefs = tmp_path / "subfix_generate_prefs.json"
    run_lua("prefs_path = " + json.dumps(str(prefs)))
    support = section("local function shell_quote(", "-- 模块可独立加载")
    support += section("local function trim_text(", "local function file_exists(")
    support += section("local function json_escape(", "local function get_checkbox_checked(")
    support += """
        local function read_text_file(path)
            local f = io.open(path, 'rb'); if not f then return nil end
            local text = f:read('*a'); f:close(); return text
        end
        local function write_text_file(path, text)
            if fail_write then return false end
            local f = assert(io.open(path, 'wb')); f:write(text); f:close(); return true
        end
        local function generate_prefs_file_path() return prefs_path end
    """
    support += section("local function normalize_doubao_backend(", "local function load_generate_hotword_entries(")
    run_lua(support + """
        save_engine = save_last_engine_backend
        save_doubao = save_doubao_backend_preference
        local TRACK_CHECKED_MARK, TRACK_UNCHECKED_MARK = 'yes', 'no'
        function resolve_asr_paths() return {hotwords = 'hotwords.json', reference_base = prefs_path .. '.reference'} end
        local function load_generate_hotword_entries() return entries or {{term = 'SubFix'}} end
        local function inspect_local_qwen()
            assert(not forbid_model_inspection, 'cloud generation inspected local models')
            return model_status or {ready = true, aligner = 'aligner.gguf'}
        end
        local function file_exists(path) return path == 'aligner.gguf' end
        local runtime_options
        function reference_text() return runtime_options.reference_text end
        function new_generation(fallback, project_id, project_name)
            local project = {GetUniqueId = function() return project_id end,
                GetName = function() return project_name or '同名项目' end}
            if project_id == nil then project_id = 'A' end
            runtime_options = {correction_reference = fallback, project_reference_path = project_reference_path(project)}
        end
        new_generation()
        local function format_audio_source_label() return 'A1' end
        local function set_tree_item_text(item, column, text)
            item.Text = item.Text or {}; item.Text[column] = text
        end
        local function get_tree_event_value(event, keys)
            for _, key in ipairs(keys) do if event[key] then return event[key] end end
        end
        local function get_selected_tree_node() return nil end
        local function safe_refresh_tree_widget() end
        local function doubao_credentials_configured() return true end
        local ui_timer_handlers = {}
    """ + section("local function register_ui_timer(", "local function basename(") + section(
        "SUBFIX_WINDOW_GEOMETRY = SUBFIX_WINDOW_GEOMETRY or {}", "local function read_text_file("
    ) + """
        screen_probes = 0
        SUBFIX_WINDOW_GEOMETRY.resolve_screen_bounds = function()
            screen_probes = screen_probes + 1
            return {x = 0, y = 0, width = 1500, height = 900}
        end
        local now = 0
        local bmd = {gettime = function() return now end}
        function advance_slice() now = now + 0.020 end
        function timer_handler() return ui_timer_handlers[scan_timer.ID] end
        local ui = setmetatable({}, {__index = function() return function(_, v)
            if type(v) == 'table' and v.ID then
                v.ColumnWidth = {}; v.AddItem = function() end
                v.NewItem = function() return {} end
                v.rows = {}
                v.Clear = function() v.rows = {} end
                v.AddTopLevelItem = function(_, item) v.rows[#v.rows + 1] = item end
                controls[v.ID] = v
            end
            return v
        end end})
        function ui:Timer(spec)
            assert(spec.SingleShot and spec.Interval == 0)
            function spec:Start() self.active = not timer_failure; return self.active end
            function spec:Stop() self.active = false end
            scan_timer = spec
            return spec
        end
        local dispatcher = {
            AddWindow = function(_, spec)
                local window = {GetItems = function() return controls end,
                    Show = function() end, Hide = function() end,
                    On = setmetatable({}, {__index = function(t, k)
                        local events = {}; rawset(t, k, events); return events
                    end})}
                windows[spec.ID] = window
                return window
            end,
            RunLoop = function() interaction(windows.GenerateSelectionWindow, controls) end,
            ExitLoop = function() end,
        }
    """ + section("local function start_audio_scan(", "local function progress_elapsed_text(") + """
        function open_dialog(track_indices, scope, load)
            controls = {}; windows = {}
            if load then return show_audio_track_selection_dialog({load = load}, scope or {}, 24) end
            local sources = {}
            for _, index in ipairs(track_indices or {1}) do
                sources[#sources + 1] = {track_index = index}
            end
            return show_audio_track_selection_dialog(sources, scope or {}, 24)
        end
        function click_track(window, items, index)
            window.On.GenerateAudioTrackTree.ItemClicked({item = items.GenerateAudioTrackTree.rows[index]})
        end
        function assert_checked_tracks(items, expected)
            local selected = {}
            for _, index in ipairs(expected) do selected[index] = true end
            for index, item in ipairs(items.GenerateAudioTrackTree.rows) do
                assert(item.Text[0] == (selected[index] and 'yes' or 'no'),
                    'unexpected selection on track row ' .. index)
            end
        end
    """)
    return run_lua, prefs


def test_staged_track_scan_preserves_settings_and_waits_for_all_tracks(dialog):
    run, _ = dialog
    run("""
        local reads = 0
        local function load(step)
            reads = reads + 1
            advance_slice()
            step(1, 2)
            reads = reads + 1
            return {{track_index = 1}, {track_index = 4}}
        end
        interaction = function(w, items)
            assert(reads == 0 and screen_probes == 1)
            assert(items.GenerateSelectionConfirmBtn.Enabled)
            w.On.GenerateSubtitleLengthShortBtn.Clicked()
            local tick = assert(timer_handler())
            tick()
            assert(reads == 1 and scan_timer.active and #items.GenerateAudioTrackTree.rows == 0)
            assert(items.GenerateSelectionInfoLabel.Text:find('1/2'))
            tick()
            assert(reads == 2 and not timer_handler() and not scan_timer.active)
            assert(items.GenerateSelectionConfirmBtn.Enabled)
            assert_checked_tracks(items, {1, 2})
            click_track(w, items, 1)
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local sources, _, length = open_dialog({}, {source = 'full_timeline'}, load)
        assert(#sources == 1 and sources[1].track_index == 4 and length == 10)
    """)


@pytest.mark.parametrize("initial_error", [True, False])
def test_force_recheck_reloads_sources_and_preserves_manual_choices(dialog, initial_error):
    run, _ = dialog
    run("initial_error = " + str(initial_error).lower() + """
        local scans = 0
        local function load(step, publish, control)
            scans = scans + 1
            if scans == 1 then
                assert(not control.force_refresh)
                if initial_error then return nil, 'offline' end
                control.cache_hits = 2
                return {{track_index=1}, {track_index=2}}
            end
            assert(control.force_refresh and control.cache_hits == 0)
            publish({{track_index=1}, {track_index=2}, {track_index=3}}, true)
            return {{track_index=2, fresh=true}, {track_index=3, fresh=true}}
        end
        interaction = function(w, items)
            assert(not items.GenerateAudioRefreshBtn.Enabled)
            timer_handler()()
            assert(items.GenerateAudioRefreshBtn.Enabled)
            if initial_error then
                assert(not items.GenerateSelectionConfirmBtn.Enabled)
            else
                assert(items.GenerateSelectionInfoLabel.Text:find('已复用'))
                click_track(w, items, 1)
            end
            w.On.GenerateSubtitleLengthShortBtn.Clicked()
            w.On.GenerateAudioRefreshBtn.Clicked()
            local tick = assert(timer_handler())
            assert(not items.GenerateAudioRefreshBtn.Enabled and items.GenerateSelectionConfirmBtn.Enabled)
            w.On.GenerateAudioRefreshBtn.Clicked()
            tick()
            w.On.GenerateSelectionConfirmBtn.Clicked()
            assert(not items.GenerateAudioRefreshBtn.Enabled)
            tick()
            assert(not timer_handler())
        end
        local sources, _, length = open_dialog({}, {source='full_timeline'}, load)
        assert(scans == 2 and length == 10 and sources[1].fresh)
        assert(#sources == (initial_error and 2 or 1) and sources[1].track_index == 2)
    """)


@pytest.mark.parametrize("scope,expected", [("full_timeline", 2), ("in_out", 1)])
def test_generate_on_first_frame_submits_once_only_after_verification(dialog, scope, expected):
    run, prefs = dialog
    run("expected = " + str(expected) + "; scope_name = " + json.dumps(scope) + """
        local reads = 0
        interaction = function(w, items)
            assert(reads == 0 and items.GenerateSelectionConfirmBtn.Enabled)
            w.On.GenerateSubtitleLengthShortBtn.Clicked()
            w.On.GenerateSelectionConfirmBtn.Clicked()
            assert(not items.GenerateSelectionConfirmBtn.Enabled and not items.GenerateAudioTrackTree.Enabled)
            assert(items.GenerateSelectionCancelBtn.Enabled ~= false)
            w.On.GenerateSelectionConfirmBtn.Clicked()
            local tick = assert(timer_handler())
            tick()
            assert(reads == 0 and scan_timer.active)
            assert(not io.open(prefs_path, 'r'), 'saved before validation')
            tick()
            assert(reads == 1 and not timer_handler())
            tick()
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local selected, _, length = open_dialog({}, {source=scope_name}, function(step, publish, control)
            assert(control.request)
            publish({{track_index=1}, {track_index=2}, {track_index=3}}, true)
            reads = reads + 1
            return {{track_index=2,track_sources={{},{}}}, {track_index=3,track_sources={{}}}}
        end)
        assert(reads == 1 and #selected == expected and selected[1].track_index == 2 and length == 10)
    """)
    assert json.loads(prefs.read_text())["max_chars"] == 10


@pytest.mark.parametrize("mode", ["success", "missing", "model", "cancel"])
def test_selected_scan_finishes_before_other_tracks_or_recovers_safely(dialog, mode):
    run, prefs = dialog
    run("mode = " + json.dumps(mode) + """
        local resumed = false
        if mode == 'model' then model_status = {ready=false, aligner=''} end
        interaction = function(w, items)
            local tick = assert(timer_handler())
            tick()
            click_track(w, items, 1)
            click_track(w, items, 3)
            w.On.GenerateSelectionConfirmBtn.Clicked()
            if mode == 'cancel' then w.On.GenerateSelectionWindow.Close() end
            tick()
            if mode == 'success' or mode == 'cancel' then
                assert(not resumed and not scan_timer.active and not timer_handler())
                tick()
                return
            end
            assert(scan_timer.active and items.GenerateSelectionConfirmBtn.Enabled)
            tick()
            assert(resumed and not timer_handler())
            if mode == 'model' then
                windows.GenerateQwenDownloadWindow.On.GenerateQwenDownloadConfirmBtn.Clicked()
            else
                assert(items.GenerateSelectionInfoLabel.Text:find('A3'))
                assert_checked_tracks(items, {})
                w.On.GenerateSelectionCancelBtn.Clicked()
            end
        end
        local tracks, _, _, _, _, err = open_dialog({}, {source='in_out'}, function(step, publish, control)
            publish({{track_index=1},{track_index=2},{track_index=3}}, true)
            assert(control.request.tracks[3] and not control.request.tracks[1])
            local selected = {track_index=3,track_sources={{}, {}}}
            control.publish_selected(mode == 'missing' and {} or {selected})
            resumed = true
            return mode == 'missing' and {{track_index=2}} or {{track_index=2}, selected}
        end)
        if mode == 'success' then
            assert(#tracks == 1 and tracks[1].track_index == 3 and #tracks[1].track_sources == 2)
        elseif mode == 'model' then
            assert(not tracks and err == '__subfix_model_center__')
        else
            assert(not tracks and err == '已取消')
        end
    """)
    assert prefs.exists() == (mode == "success")


def test_unexpected_dialog_exit_never_starts_generation(dialog):
    run, _ = dialog
    run("""
        interaction = function() end
        local tracks, _, _, _, _, err = open_dialog({1, 2})
        assert(not tracks and err == '已取消')
    """)


def test_missing_explicit_track_requires_another_click_before_using_subset(dialog):
    run, prefs = dialog
    run("""
        interaction = function(w, items)
            local tick = timer_handler()
            tick()
            click_track(w, items, 2)
            click_track(w, items, 3)
            w.On.GenerateSelectionConfirmBtn.Clicked()
            tick()
            assert(items.GenerateSelectionConfirmBtn.Enabled)
            assert(items.GenerateSelectionInfoLabel.Text:find("A2"))
            assert(not io.open(prefs_path, 'r'))
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local selected = open_dialog({}, {source='in_out'}, function(step, publish)
            publish({{track_index=1}, {track_index=2}, {track_index=3}}, true)
            return {{track_index=1}, {track_index=3}}
        end)
        assert(#selected == 2 and selected[2].track_index == 3)
    """)
    assert json.loads(prefs.read_text())["selected_audio_tracks"] == [1, 3]


@pytest.mark.parametrize("action", ["untouched", "changed", "empty", "cancel"])
def test_unverified_tracks_reconcile_by_number_before_generation(dialog, action):
    run, prefs = dialog
    prefs.write_text(json.dumps({"audio_track_count": 2, "selected_audio_tracks": [3]}))
    run("action = " + json.dumps(action) + """
        local tick, scanned = nil, false
        interaction = function(w, items)
            tick = assert(timer_handler())
            tick()
            local tree = items.GenerateAudioTrackTree
            assert(not scanned and #tree.rows == 4 and items.GenerateSelectionConfirmBtn.Enabled)
            if action == 'changed' then
                click_track(w, items, 1)
                click_track(w, items, 2)
            end
            w.On.GenerateSelectionConfirmBtn.Clicked()
            assert(not items.GenerateSelectionConfirmBtn.Enabled and not items.GenerateAudioTrackTree.Enabled)
            assert(items.GenerateSelectionInfoLabel.Text:find('自动生成'))
            if action == 'cancel' then w.On.GenerateSelectionCancelBtn.Clicked(); return end
            tick()
            if action == 'empty' then
                assert(#tree.rows == 0 and not items.GenerateSelectionConfirmBtn.Enabled)
                w.On.GenerateSelectionCancelBtn.Clicked()
                return
            end
            assert(#tree.rows == 2 and not items.GenerateSelectionConfirmBtn.Enabled)
            assert_checked_tracks(items, {action == 'changed' and 1 or 2})
            tick()
            assert(#tree.rows == 2 and not timer_handler())
        end
        local selected = open_dialog({}, {source='in_out'}, function(step, publish)
            publish({{track_index=1},{track_index=2},{track_index=3},{track_index=4}}, true)
            scanned = true
            if action == 'empty' then return nil, '没有可读取的片段' end
            publish({{track_index=2},{track_index=3}})
            return {{track_index=2,track_sources={{},{}}},{track_index=3,track_sources={{}}}}
        end)
        tick()
        assert(not timer_handler() and not scan_timer.active)
        if action == 'cancel' then assert(not scanned and not selected)
        elseif action == 'empty' then assert(not selected)
        else
            assert(#selected == 1 and selected[1].track_index == (action == 'changed' and 2 or 3))
            assert(#selected[1].track_sources == (action == 'changed' and 2 or 1))
        end
    """)


@pytest.mark.parametrize("cancel", [False, True])
def test_track_choices_during_scan_survive_final_clip_loading(dialog, cancel):
    run, prefs = dialog
    prefs.write_text(json.dumps({"audio_track_count": 2, "selected_audio_tracks": [4]}))
    run("cancel_preview = " + str(cancel).lower() + """
        local finished, tick = false, nil
        interaction = function(w, items)
            tick = assert(timer_handler())
            tick()
            assert(not finished and #items.GenerateAudioTrackTree.rows == 2)
            assert_checked_tracks(items, {2})
            assert(items.GenerateSelectionConfirmBtn.Enabled)
            click_track(w, items, 1)
            click_track(w, items, 2)
            w.On.GenerateSelectionConfirmBtn.Clicked()
            assert(not items.GenerateSelectionConfirmBtn.Enabled)
            click_track(w, items, 2)
            if cancel_preview then
                w.On.GenerateSelectionCancelBtn.Clicked()
                return
            end
            tick()
            assert(finished and #items.GenerateAudioTrackTree.rows == 2)
            assert_checked_tracks(items, {1})
        end
        local selected = open_dialog({}, {source='in_out'}, function(step, preview)
            preview({{track_index=1}, {track_index=4}})
            finished = true
            return {{track_index=1, track_sources={{}, {}}}, {track_index=4, track_sources={{}}}}
        end)
        tick()
        assert(not timer_handler() and not scan_timer.active)
        if cancel_preview then
            assert(not finished and not selected)
        else
            assert(#selected == 1 and selected[1].track_index == 1 and #selected[1].track_sources == 2)
        end
    """)


@pytest.mark.parametrize("exit_action", ["cancel", "close", "loop_exit"])
def test_staged_track_scan_drops_queued_callbacks_on_exit(dialog, exit_action):
    run, _ = dialog
    run("exit_action = " + json.dumps(exit_action) + """
        local reads, tick = 0
        interaction = function(w, items)
            tick = assert(timer_handler())
            tick()
            w.On.GenerateSelectionConfirmBtn.Clicked()
            assert(not items.GenerateSelectionConfirmBtn.Enabled)
            if exit_action == 'cancel' then w.On.GenerateSelectionCancelBtn.Clicked()
            elseif exit_action == 'close' then w.On.GenerateSelectionWindow.Close() end
            if exit_action ~= 'loop_exit' then assert(not timer_handler() and not scan_timer.active) end
        end
        local selected, _, _, _, _, err = open_dialog({}, {}, function(step)
            reads = reads + 1
            advance_slice()
            step(1, 2)
            reads = reads + 1
            return {{track_index = 1}}
        end)
        tick()
        assert(not selected and err == '已取消' and reads == 1)
        assert(not timer_handler() and not scan_timer.active)
    """)


def test_failed_scan_and_timer_fallback(dialog):
    run, _ = dialog
    run("""
        interaction = function(w, items)
            timer_handler()()
            assert(items.GenerateSelectionInfoLabel.Text == '时间线没有音频轨')
            assert(not items.GenerateSelectionConfirmBtn.Enabled)
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        local selected, _, _, _, _, err = open_dialog({}, {}, function() return nil, '时间线没有音频轨' end)
        assert(not selected and err == '时间线没有音频轨' and not timer_handler())
        timer_failure = true
        interaction = function(w, items)
            assert(screen_probes == 2 and items.GenerateSelectionConfirmBtn.Enabled)
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local tracks = open_dialog({}, {}, function(step)
            advance_slice()
            step(1, 1)
            return {{track_index = 3}}
        end)
        assert(tracks[1].track_index == 3 and not timer_handler())
    """)


@pytest.mark.parametrize("use_return", [True, False])
def test_hotword_return_and_button_add_validate_and_save(dialog, use_return):
    run, _ = dialog
    run("use_return = " + str(use_return).lower())
    run('''
        entries = {}; save_count = 0
        function save_generate_hotword_entries(values)
            save_count = save_count + 1
            saved_entries = values
            return true
        end
        interaction = function(w, items)
            w.On.GenerateHotwordManageBtn.Clicked()
            local library = windows.GenerateHotwordLibraryWindow
            local input = items.GenerateHotwordTermInput
            local tree = items.GenerateHotwordTree
            assert(input.Events.ReturnPressed == true)
            local add = use_return and library.On.GenerateHotwordTermInput.ReturnPressed
                or library.On.GenerateHotwordAddBtn.Clicked
            input.Text = '   '
            add()
            assert(#tree.rows == 0)
            assert(items.GenerateHotwordStatusLabel.Text == '请填写标准词')
            input.Text = '  DaVinci Resolve  '
            add()
            assert(#tree.rows == 1 and tree.rows[1].Text[0] == 'DaVinci Resolve')
            assert(input.Text == '')
            add()
            assert(#tree.rows == 1, 'empty repeated submit added another word')
            input.Text = '达芬奇'
            add()
            assert(#tree.rows == 2 and tree.rows[2].Text[0] == '达芬奇')
            assert(input.Text == '')
            assert(items.GenerateHotwordToggleBtn.Text:find('2 条', 1, true))
            assert(save_count == 0, 'addition changed the save-on-completion behavior')
            library.On.GenerateHotwordCloseBtn.Clicked()
            assert(save_count == 1 and #saved_entries == 2)
            assert(saved_entries[1].term == 'DaVinci Resolve')
            assert(saved_entries[2].term == '达芬奇')
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog()
    ''')


def test_generation_restores_length_and_disabled_hotwords_after_model_changes(dialog):
    run, prefs = dialog
    run("""
        interaction = function(w)
            w.On.GenerateSubtitleLengthShortBtn.Clicked()
            w.On.GenerateHotwordToggleBtn.Clicked()
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local _, _, length, _, hotwords = open_dialog()
        assert(length == 10 and hotwords == nil)
        assert(save_doubao('doubao_asr_v2'))
        assert(save_engine('doubao_asr_v2'))
        interaction = function(w, items)
            assert(items.GenerateSubtitleLengthShortBtn.Text:match('^yes'), 'short length was not restored')
            assert(items.GenerateHotwordToggleBtn.Text:match('^no'), 'disabled hotwords were not restored')
            w.On.GenerateSubtitleLengthStandardBtn.Clicked()
            w.On.GenerateHotwordToggleBtn.Clicked()
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local _, _, length, backend, hotwords = open_dialog()
        assert(length == 25 and backend == 'doubao_asr_v2' and hotwords == 'hotwords.json')
    """)
    saved = json.loads(prefs.read_text())
    assert saved["max_chars"] == 25
    assert saved["hotwords_enabled"] is True


@pytest.mark.parametrize("backend", ["doubao_asr", "doubao_asr_v2"])
def test_cloud_generation_does_not_require_local_models(dialog, backend):
    run, _ = dialog
    run("cloud_backend = " + json.dumps(backend))
    run('''
        model_status = {ready = false, aligner = ''}
        forbid_model_inspection = true
        assert(save_doubao(cloud_backend))
        assert(save_engine(cloud_backend))
        interaction = function(w) w.On.GenerateSelectionConfirmBtn.Clicked() end
        local sources, _, _, backend, _, err = open_dialog()
        assert(sources and backend == cloud_backend and err == nil)
    ''')


def test_missing_aligner_routes_local_generation_to_model_center(dialog):
    run, _ = dialog
    run('''
        model_status = {ready = false, aligner = ''}
        assert(save_engine('auto'))
        interaction = function(w)
            w.On.GenerateSelectionConfirmBtn.Clicked()
            windows.GenerateQwenDownloadWindow.On.GenerateQwenDownloadConfirmBtn.Clicked()
        end
        local sources, _, _, _, _, err = open_dialog()
        assert(sources == nil and err == '__subfix_model_center__')
    ''')


def test_model_center_round_trip_preserves_unsaved_generation_choices(dialog):
    run, prefs = dialog
    run('''
        assert(save_engine('auto'))
        interaction = function(w, items)
            w.On.GenerateSubtitleLengthShortBtn.Clicked()
            click_track(w, items, 1)
            click_track(w, items, 2)
            items.GenerateReferenceText.PlainText = '项目内草稿'
            w.On.GenerateReferenceToggleBtn.Clicked()
            model_status = {ready = false, aligner = ''}
            w.On.GenerateSelectionConfirmBtn.Clicked()
            windows.GenerateQwenDownloadWindow.On.GenerateQwenDownloadConfirmBtn.Clicked()
        end
        local _, _, _, _, _, err = open_dialog({1, 2})
        assert(err == '__subfix_model_center__')
        interaction = function(w, items)
            assert(items.GenerateSubtitleEngineQwenBtn.Text:match('^yes'))
            assert(items.GenerateSubtitleLengthShortBtn.Text:match('^yes'))
            assert_checked_tracks(items, {2})
            assert(items.GenerateReferenceText.PlainText == '项目内草稿')
            assert(items.GenerateReferenceToggleBtn.Text:match('^no'))
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog({1, 2})
    ''')
    assert json.loads(prefs.read_text())["last_engine_backend"] == "auto"


@pytest.mark.parametrize("seed", [{}, {"max_chars": 999, "hotwords_enabled": "false"}, {"last_engine_backend": "doubao_asr_v2"}])
def test_legacy_or_invalid_preferences_keep_defaults_and_cancel_does_not_save(dialog, seed):
    run, prefs = dialog
    prefs.write_text(json.dumps(seed))
    run("""
        assert(save_engine('auto'))
        interaction = function(w, items)
            assert(items.GenerateSubtitleLengthStandardBtn.Text:match('^yes'))
            assert(items.GenerateHotwordToggleBtn.Text:match('^yes'))
            w.On.GenerateSubtitleLengthShortBtn.Clicked()
            w.On.GenerateHotwordToggleBtn.Clicked()
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog()
        interaction = function(w, items)
            assert(items.GenerateSubtitleLengthStandardBtn.Text:match('^yes'))
            assert(items.GenerateHotwordToggleBtn.Text:match('^yes'))
            w.On.GenerateSelectionWindow.Close()
        end
        open_dialog()
    """)


def test_empty_library_cannot_be_enabled_by_stale_preference(dialog):
    run, prefs = dialog
    prefs.write_text('{"hotwords_enabled": true, "max_chars": 10}')
    run("""
        entries = {}
        interaction = function(w, items)
            assert(items.GenerateHotwordToggleBtn.Text:match('^no'))
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local _, _, length, _, hotwords = open_dialog()
        assert(length == 10 and hotwords == nil)
    """)


def test_track_selection_survives_reopening_and_model_preference_updates(dialog):
    run, prefs = dialog
    run("""
        interaction = function(w, items)
            assert_checked_tracks(items, {1})
            click_track(w, items, 1)
            click_track(w, items, 2)
            click_track(w, items, 3)
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local selected = open_dialog({1, 2, 4})
        assert(#selected == 2 and selected[1].track_index == 2 and selected[2].track_index == 4)
        assert(save_doubao('doubao_asr_v2'))
        assert(save_engine('doubao_asr_v2'))
        interaction = function(w, items)
            assert_checked_tracks(items, {2, 3})
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        open_dialog({1, 2, 4})
    """)
    saved = json.loads(prefs.read_text())
    assert saved["audio_track_count"] == 3
    assert saved["selected_audio_tracks"] == [2, 4]


@pytest.mark.parametrize("tracks", [[1, 2], [1, 2, 3, 4]])
def test_track_count_change_resets_selection_and_remembers_new_choice(dialog, tracks):
    run, prefs = dialog
    prefs.write_text(json.dumps({"audio_track_count": 3, "selected_audio_tracks": [2, 3]}))
    run("new_tracks = {" + ",".join(map(str, tracks)) + "}")
    run("""
        interaction = function(w, items)
            assert_checked_tracks(items, {1})
            click_track(w, items, 2)
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        open_dialog(new_tracks)
        interaction = function(w, items)
            assert_checked_tracks(items, {1, 2})
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        open_dialog(new_tracks)
    """)
    saved = json.loads(prefs.read_text())
    assert saved["audio_track_count"] == len(tracks)
    assert saved["selected_audio_tracks"] == [1, 2]


@pytest.mark.parametrize("exit_event", ["GenerateSelectionCancelBtn", "GenerateSelectionWindow"])
def test_cancel_or_close_does_not_overwrite_saved_tracks(dialog, exit_event):
    run, prefs = dialog
    seed = {"audio_track_count": 3, "selected_audio_tracks": [2]}
    prefs.write_text(json.dumps(seed))
    event = "Close" if exit_event == "GenerateSelectionWindow" else "Clicked"
    run("""
        interaction = function(w, items)
            assert_checked_tracks(items, {2})
            click_track(w, items, 1)
            w.On.""" + exit_event + "." + event + """()
        end
        local selected = open_dialog({1, 2, 3})
        assert(selected == nil)
        interaction = function(w, items)
            assert_checked_tracks(items, {2})
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog({1, 2, 3})
    """)
    assert json.loads(prefs.read_text()) == seed


def test_confirming_empty_selection_does_not_overwrite_saved_tracks(dialog):
    run, prefs = dialog
    seed = {"audio_track_count": 2, "selected_audio_tracks": [2]}
    prefs.write_text(json.dumps(seed))
    run("""
        interaction = function(w, items)
            assert_checked_tracks(items, {2})
            click_track(w, items, 2)
            w.On.GenerateSelectionConfirmBtn.Clicked()
            assert(items.GenerateSelectionInfoLabel.Text:find('至少选择'))
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog({1, 2})
    """)
    assert json.loads(prefs.read_text()) == seed


@pytest.mark.parametrize("saved", [None, "invalid", [], [99], [False, -1, 1.5]])
def test_missing_or_invalid_saved_tracks_default_to_first_available_track(dialog, saved):
    run, prefs = dialog
    prefs.write_text(json.dumps({"audio_track_count": 2, "selected_audio_tracks": saved}))
    run("""
        interaction = function(w, items)
            assert_checked_tracks(items, {1})
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local selected = open_dialog({3, 5})
        assert(#selected == 1 and selected[1].track_index == 3)
    """)


def test_full_timeline_selects_all_tracks_and_keeps_marked_range_preferences(dialog):
    run, prefs = dialog
    prefs.write_text(json.dumps({"audio_track_count": 3, "selected_audio_tracks": [2]}))
    run("""
        interaction = function(w, items)
            assert_checked_tracks(items, {1, 2, 3})
            click_track(w, items, 2)
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        local sources = open_dialog({1, 2, 4}, {source='full_timeline'})
        assert(#sources == 2 and sources[1].track_index == 1 and sources[2].track_index == 4)
    """)
    assert json.loads(prefs.read_text())["selected_audio_tracks"] == [2]

@pytest.mark.parametrize("extension", ["txt", "md", "docx"])
def test_generation_can_import_edit_and_clear_reference(dialog, tmp_path, extension):
    import subprocess
    run, _ = dialog
    src = tmp_path / "小林's 采访.txt"
    src.write_text("小林与演播嘉宾", encoding="utf-8")
    target = src.with_suffix("." + extension)
    if extension == "docx":
        subprocess.run(["/usr/bin/textutil", "-convert", "docx", "-output", str(target), str(src)], check=True)
    elif extension == "md":
        target.write_bytes(src.read_bytes())
    run("document_path = " + json.dumps(str(target), ensure_ascii=False))
    run("""
        fusion_app = {RequestFile = function() return document_path end}
        interaction = function(w, items)
            w.On.GenerateReferenceManageBtn.Clicked()
            local editor = windows.GenerateReferenceWindow
            assert(items.GenerateReferenceToggleBtn.Text == 'no 0 字')
            editor.On.GenerateReferenceImport.Clicked()
            assert(items.GenerateReferenceToggleBtn.Text == 'yes 7 字')
            assert(items.GenerateReferenceText.PlainText == '小林与演播嘉宾')
            editor.On.GenerateReferenceClear.Clicked()
            assert(items.GenerateReferenceText.PlainText == '')
            items.GenerateReferenceText.PlainText = '剪辑采访'
            editor.On.GenerateReferenceDone.Clicked()
            w.On.GenerateReferenceToggleBtn.Clicked()
            assert(items.GenerateReferenceToggleBtn.Text == 'no 4 字')
            assert(items.GenerateReferenceText.PlainText == '剪辑采访')
            w.On.GenerateReferenceToggleBtn.Clicked()
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        open_dialog()
        assert(reference_text() == '剪辑采访')
    """)


def test_disabling_reference_skips_it_for_generation(dialog):
    run, _ = dialog
    run("""
        interaction = function(w, items)
            w.On.GenerateReferenceManageBtn.Clicked()
            local editor = windows.GenerateReferenceWindow
            items.GenerateReferenceText.PlainText = '现场采访'
            editor.On.GenerateReferenceText.TextChanged()
            editor.On.GenerateReferenceWindow.Close()
            assert(items.GenerateReferenceToggleBtn.Text == 'yes 4 字')
            w.On.GenerateReferenceToggleBtn.Clicked()
            w.On.GenerateReferenceManageBtn.Clicked()
            assert(items.GenerateReferenceText.PlainText == '现场采访')
            editor.On.GenerateReferenceDone.Clicked()
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        assert(open_dialog())
        assert(reference_text() == '')
    """)


def test_reference_text_and_toggle_survive_fresh_generation_dialogs(dialog):
    run, prefs = dialog
    sample = '采访 "小林" 🎬\n第二行\\人名\t关键词\f末尾'
    run("sample = " + json.dumps(sample, ensure_ascii=False))
    run("""
        new_generation('矫正文稿')
        interaction = function(w, items)
            assert(items.GenerateReferenceText.PlainText == '')
            assert(items.GenerateReferencePrevious.Visible and items.GenerateReferencePrevious.Text == '载入矫正文稿')
            windows.GenerateReferenceWindow.On.GenerateReferencePrevious.Clicked()
            assert(items.GenerateReferenceText.PlainText == '矫正文稿')
            items.GenerateReferenceText.PlainText = sample
            windows.GenerateReferenceWindow.On.GenerateReferenceDone.Clicked()
            w.On.GenerateReferenceToggleBtn.Clicked()
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog()
        new_generation('更新后的矫正文稿')
        interaction = function(w, items)
            assert(items.GenerateReferenceText.PlainText == sample)
            assert(items.GenerateReferenceToggleBtn.Text:match('^no'))
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        assert(open_dialog() and reference_text() == '')
        new_generation(nil)
        interaction = function(w)
            w.On.GenerateReferenceToggleBtn.Clicked()
            w.On.GenerateSelectionWindow.Close()
        end
        open_dialog()
        new_generation(nil)
        interaction = function(w, items)
            assert(items.GenerateReferenceToggleBtn.Text:match('^yes'))
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        assert(open_dialog() and reference_text() == sample)
    """)
    assert json.loads(Path(str(prefs) + ".reference.41.json").read_text()) == {"text": sample, "enabled": True}


@pytest.mark.parametrize("initial", ["", "上次文稿"])
def test_explicitly_cleared_reference_stays_empty(dialog, initial):
    run, _ = dialog
    run("initial = " + json.dumps(initial, ensure_ascii=False))
    run("""
        new_generation()
        interaction = function(w)
            controls.GenerateReferenceText.PlainText = initial
            windows.GenerateReferenceWindow.On.GenerateReferenceClear.Clicked()
            w.On.GenerateSelectionWindow.Close()
        end
        open_dialog()
        new_generation('新的矫正文稿')
        interaction = function(w, items)
            assert(items.GenerateReferenceText.PlainText == '')
            assert(items.GenerateReferenceToggleBtn.Text == 'no 0 字')
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        assert(open_dialog() and reference_text() == '')
    """)


def test_failed_reference_save_preserves_previous_copy(dialog):
    run, prefs = dialog
    run("""
        interaction = function(w, items)
            local editor = windows.GenerateReferenceWindow
            items.GenerateReferenceText.PlainText = '已保存'
            editor.On.GenerateReferenceDone.Clicked()
            fail_write = true
            items.GenerateReferenceText.PlainText = '新文稿'
            editor.On.GenerateReferenceDone.Clicked()
            assert(items.GenerateReferenceStatus.Text:find('保存失败'))
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        assert(open_dialog() and reference_text() == '新文稿')
    """)
    path = Path(str(prefs) + ".reference.41.json")
    assert json.loads(path.read_text()) == {"text": "已保存", "enabled": True}
    assert not list(path.parent.glob(path.name + ".*"))


def test_switching_projects_restores_each_text_and_toggle(dialog):
    run, _ = dialog
    run("""
        local function check(project_id, name, text, checked, edit)
            new_generation('全局矫正文稿', project_id, name)
            interaction = function(w, items)
                assert(items.GenerateReferenceText.PlainText == text)
                assert(items.GenerateReferenceToggleBtn.Text:match(checked and '^yes' or '^no'))
                if edit then edit(w, items, windows.GenerateReferenceWindow) end
                w.On.GenerateSelectionConfirmBtn.Clicked()
            end
            assert(open_dialog())
            return reference_text()
        end
        assert(check('A', '采访', '', false, function(w, items, editor)
            items.GenerateReferenceText.PlainText = '甲稿'
            editor.On.GenerateReferenceDone.Clicked()
            w.On.GenerateReferenceToggleBtn.Clicked()
        end) == '')
        assert(check('a', '采访', '', false, function(w, items, editor)
            items.GenerateReferenceText.PlainText = '乙稿'
            editor.On.GenerateReferenceWindow.Close()
        end) == '乙稿')
        assert(check('A', '改名后的采访', '甲稿', false) == '')
        assert(check('a', '采访', '乙稿', true, function(w, items, editor)
            editor.On.GenerateReferenceClear.Clicked()
        end) == '')
        assert(check('A', '改名后的采访', '甲稿', false) == '')
        assert(check('a', '采访', '', false) == '')
    """)


def test_legacy_reference_can_be_adopted_explicitly_by_one_project(dialog):
    run, prefs = dialog
    legacy = Path(str(prefs) + ".reference.json")
    legacy.write_text(json.dumps({"text": "旧文稿", "enabled": False}, ensure_ascii=False))
    run("""
        interaction = function(w, items)
            assert(items.GenerateReferenceText.PlainText == '')
            assert(items.GenerateReferencePrevious.Visible and items.GenerateReferencePrevious.Text == '载入旧版文稿')
            windows.GenerateReferenceWindow.On.GenerateReferencePrevious.Clicked()
            assert(items.GenerateReferenceToggleBtn.Text == 'no 3 字')
            windows.GenerateReferenceWindow.On.GenerateReferenceDone.Clicked()
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog()
        new_generation(nil, 'B')
        interaction = function(w, items)
            assert(items.GenerateReferenceText.PlainText == '')
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        assert(open_dialog() and reference_text() == '')
        new_generation(nil, 'A')
        interaction = function(w, items)
            assert(items.GenerateReferenceText.PlainText == '旧文稿')
            assert(items.GenerateReferenceToggleBtn.Text == 'no 3 字')
            assert(not items.GenerateReferencePrevious.Visible)
            w.On.GenerateSelectionCancelBtn.Clicked()
        end
        open_dialog()
    """)
    assert json.loads(legacy.read_text())["text"] == "旧文稿"


def test_missing_project_identity_keeps_reference_session_local(dialog):
    run, prefs = dialog
    run("""
        new_generation(nil, false)
        interaction = function(w, items)
            assert(items.GenerateReferenceStatus.Text:find('仅用于本次'))
            items.GenerateReferenceText.PlainText = '临时使用'
            w.On.GenerateSelectionConfirmBtn.Clicked()
        end
        assert(open_dialog() and reference_text() == '临时使用')
    """)
    assert not list(prefs.parent.glob("*.reference*"))
