"""Exercise the find-input event with the existing subtitle search pipeline."""

from pathlib import Path

# Reuse the isolated Resolve LuaJIT harness; no live subtitle data is accessed.
from test_normalize_length_options import run_lua


SOURCE = (Path(__file__).resolve().parents[1] / "SubFix.lua").read_text(encoding="utf-8")


def section(start, end):
    return SOURCE[SOURCE.index(start):SOURCE.index(end, SOURCE.index(start))]


def test_batch_find_filters_preview_without_replacing_subtitles(run_lua):
    assert "function win.On.FindInput.TextChanged(ev)" in SOURCE
    search_functions = section("local function sync_search_control(", "local function get_selected_tree_node(")
    do_search = section("local function do_search(", "function resolve_subtitle_navigation_frame(")
    debounce = section("function schedule_debounced_search(", "local function open_full_window(")
    events = section("function win.On.SearchBox.TextChanged(ev)", "-- 批量替换按钮")
    run_lua('''
        local search_text = "普通字幕"
        local schedules = 0
        local rendered = nil
        current_search_query = ""
        current_rows = {{text = "使用 FX5 拍摄"}, {text = "FX5 和 FX50"},
            {text = "普通字幕"}, {text = "版本 a.b [test]"}}
        SEARCH_VIEW = {cache = {}, dataset_revision = 1, large_dataset_threshold = 800,
            max_tree_render_rows = 300, search_early_stop_limit = 300,
            modes = {full = "full", preview = "preview", search = "search"}}
        trim = function(text) return tostring(text):match("^%s*(.-)%s*$") end
        local items = {FindInput = {Text = ""}, ReplaceInput = {Text = "替换结果"}}
        win = {Find = function(_, id) return items[id] end,
            On = {SearchBox = {}, FindInput = {}}}
        items.SearchBox = setmetatable({}, {
            __index = function() return search_text end,
            __newindex = function(_, _, value)
                search_text = value
                win.On.SearchBox.TextChanged({Text = value})
            end})
        find_window_item = function(_, id) return items[id] end
        resolve_window = function(window) return window end
        restart_ui_timer = function() schedules = schedules + 1 end
    ''' + search_functions + do_search + debounce + events + '''
        SEARCH_VIEW.render_current_view = function()
            rendered = SEARCH_VIEW.build_current_view_context()
        end
        local function find(text, expected)
            items.FindInput.Text = text
            local before = schedules
            local search_before = items.SearchBox.Text
            win.On.FindInput.TextChanged({Text = text})
            assert(schedules == before + 1, "each edit must schedule once")
            assert(items.SearchBox.Text == search_before, "find input must not rewrite search input")
            assert(pending_search_window == win)
            do_search(pending_search_window)
            assert(rendered.total_count == expected)
            sync_search_control(win)
            assert(items.SearchBox.Text == search_before, "refresh must not copy find input into search")
        end
        find("FX5", 2)
        find("FX50", 1)
        find("FX5", 2)
        find("不存在", 0)
        find("a.b", 1)
        find("[test]", 1)
        find("", 4)
        find("  ", 4)
        assert(current_rows[1].text == "使用 FX5 拍摄")
        assert(current_rows[2].text == "FX5 和 FX50")
        assert(items.ReplaceInput.Text == "替换结果")
        find("FX5", 2)
        items.SearchBox.Text = "普通字幕"
        do_search(pending_search_window)
        assert(rendered.total_count == 1 and rendered.visible_rows[1].text == "普通字幕")
        assert(items.FindInput.Text == "FX5", "search input must not rewrite find input")
        items.SearchBox.Text = ""
        do_search(pending_search_window)
        assert(rendered.total_count == 4 and items.FindInput.Text == "FX5")
        find("FX50", 1)
    ''')


def test_batch_replace_matches_preview_and_preserves_literal_replacement(run_lua):
    replace = section("local function do_replace()", "function work_scopes_match(")
    run_lua("""
        local inputs = {FindInput = {}, ReplaceInput = {}, SubtitleTree = {}, StatusLabel = {Set = function() end}}
        win = {Find = function(_, key) return inputs[key] end}
        function trim(s) return s:match("^%s*(.-)%s*$") end
        frames_to_timecode = tostring
        build_tree_display_text = function(_, _, _, text) return text end
        local committed, rendered = 0, 0
        prepare_mutation_snapshot = function() return "before" end
        commit_mutation_snapshot = function(snapshot)
            assert(snapshot == "before"); committed = committed + 1
        end
        mark_dirty_row = function() end
        invalidate_search_cache = function() end
        SEARCH_VIEW = {render_current_view = function(_, options)
            assert(options.force_rebuild); rendered = rendered + 1
        end}
        queue_tree_node_text_update = function(entries, node, text) entries[node] = text end
        apply_tree_node_text_updates = function(_, _, entries)
            for node, text in pairs(entries) do assert(text == subtitle_data_map[node].text) end
        end
        report_helpers = {format_batch_change_report_line = function() return {} end,
            show_batch_result_report = function(_, entries, count) assert(#entries == count) end}
    """ + replace + """
        for _, fallback in ipairs({false, true}) do
            local function check(source, needle, replacement, expected)
                local row = {index = 1, id = "row", text = source, start_frame = 1, end_frame = 2}
                current_rows = fallback and {} or {row}
                subtitle_data_map = fallback and {node = row} or {}
                inputs.FindInput.Text = needle; inputs.ReplaceInput.Text = replacement
                local before, before_render = committed, rendered
                do_replace()
                assert(row.text == expected, row.text)
                local changed = source ~= expected
                assert(committed == before + (changed and 1 or 0))
                assert(rendered == before_render + (changed and not fallback and 1 or 0))
                if changed then assert(row.display_text == expected) end
            end
            check("在Pocket4和Pocket4P里用POCKET4p", "Pocket4p", "Pocket 4P", "在Pocket4和Pocket 4P里用Pocket 4P")
            check("X[a.b]Y", "[A.B]", " %1%% ", "X %1%% Y")
            check("AaAa", "aa", " ", "  ")
            check("前A后", "a", "", "前后")
            check("AB", "ab", "AB", "AB")
            check("AB", "", "x", "AB")
        end
    """ + section("function build_snapshot_record(", "function restore_rows_from_backup_file(")
        + section("function perform_undo()", "local function build_pending_row_map(") + """
        function clone_table(t)
            if type(t) ~= "table" then return t end
            local copy = {}
            for k, v in pairs(t) do copy[k] = clone_table(v) end
            return copy
        end
        trim_text = trim
        clone_work_scope = clone_table
        undo_stack, redo_stack, BACKUP_HISTORY_STORE_LIMIT = {}, {}, 10
        rebuild_tree_from_rows = function(rows) current_rows = rows end
        sync_work_scope_ui = function() end
        current_rows = {{id = "1", text = "原 Pocket4P", start_frame = 1, end_frame = 2}}
        inputs.FindInput.Text, inputs.ReplaceInput.Text = "Pocket4p", "Pocket 4P"
        do_replace()
        assert(#undo_stack == 1 and current_rows[1].text == "原 Pocket 4P")
        perform_undo()
        assert(#undo_stack == 0 and current_rows[1].text == "原 Pocket4P")
    """)
