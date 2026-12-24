"""Exercise the batch report and review callbacks in Resolve's LuaJIT with fake widgets."""

from pathlib import Path

import pytest

from test_normalize_length_options import run_lua


SOURCE = (Path(__file__).resolve().parents[1] / "SubFix.lua").read_text(encoding="utf-8")


def section(start, end):
    pos = SOURCE.index(start)
    return SOURCE[pos:SOURCE.index(end, pos)]


@pytest.fixture
def review(run_lua):
    run_lua(r'''
        print = function() end
        local widgets, window = {}, nil
        ui = setmetatable({}, {__index = function(_, kind)
            return function(_, attrs)
                if type(attrs) ~= "table" or not attrs.ID then return attrs end
                widgets[attrs.ID] = attrs
                if kind == "Tree" then
                    attrs.items, attrs.ColumnWidth = {}, {}
                    function attrs:SetHeaderLabels(labels) self.headers = labels end
                    function attrs:NewItem() return {Text = {}, TextColor = {}, ToolTip = {}} end
                    function attrs:AddTopLevelItem(item) table.insert(self.items, item) end
                end
                return attrs
            end
        end})
        dispatcher = {AddWindow = function(_, spec)
            window = {uid = spec.ID:match("_(%d+)$"), On = setmetatable({}, {
                __index = function(t, k) t[k] = {}; return t[k] end})}
            function window:GetItems() return widgets end
            function window:Find(id) return widgets[id] end
            function window:Show() self.visible = true end
            function window:Hide() self.visible = false end
            function window:click(id) self.On[id .. "_" .. self.uid].Clicked({}) end
            function window:get(id) return widgets[id .. "_" .. self.uid] end
            function window:toggle(index)
                local tree = self:get("BatchReviewTree")
                self.On[tree.ID].ItemClicked({item = tree.items[index], column = 0})
            end
            return window
        end}
        SUBFIX_WINDOW_GEOMETRY = {centered_geometry = function(v) return v end}
        local inputs = {FindInput = {}, ReplaceInput = {}, SubtitleTree = {},
            StatusLabel = {Set = function(_, _, text) status = text end}}
        win = {Find = function(_, id) return inputs[id] end}
        SEARCH_VIEW = {cache = {}, dataset_revision = 1, large_dataset_threshold = 800,
            max_tree_render_rows = 300, search_early_stop_limit = 300,
            modes = {full = "full", preview = "preview", search = "search"}}
        SEARCH_VIEW.render_current_view = function(_, options)
            assert(options.force_rebuild)
            visible = SEARCH_VIEW.build_current_view_context().visible_rows
        end
        undo_stack, redo_stack, BACKUP_HISTORY_STORE_LIMIT = {}, {}, 10
        PENDING_CHECKED_MARK, PENDING_UNCHECKED_MARK = "☑", "☐"
        frames_to_timecode = tostring
        get_row_timecodes = function(row) return tostring(row.start_frame), tostring(row.end_frame) end
        update_shared_status = function(_, text) status = text end
        sync_work_scope_ui = function() end
        sync_current_preview_tree = function() end
        rebuild_tree_from_rows = function(rows) current_rows = rows end
        queue_tree_node_text_update = function(entries, node, text) entries[node] = text end
        apply_tree_node_text_updates = function(_, _, entries) updated_nodes = entries end
        safe_refresh_tree_widget = function() end
    ''' + section("local function trim(s)", "local REFERENCE_SCRIPT_SOFT_LIMIT")
        + section("local report_helpers = (function()", "local function get_checkbox_checked(")
        + section("local function sanitize_tree_inline_text(", "local function set_tree_node_display_text(")
        + section("local function clear_search_cache_state(", "local function get_selected_tree_node(")
        + section("local function get_tree_event_value(", "local function set_tree_current_item(")
        + section("set_tree_item_text = function(", "function apply_preview_tree_layout(")
        + section("local function update_row_preview_display(", "local function log_pending_review_event(")
        + section("local function mark_dirty_row(", "local function sync_current_preview_tree(")
        + section("function clone_table(", "function join_path(")
        + section("function clone_work_scope(", "function build_default_work_scope(")
        + section("function build_snapshot_record(", "function restore_rows_from_backup_file(")
        + section("function perform_undo()", "local function build_pending_row_map(")
        + section("function report_helpers.apply_replacement_choices(", "function show_ai_fix_report_window(")
        + section("local function do_replace()", "function work_scopes_match(") + '''
        function row(index, text)
            return {index = index, id = tostring(index), text = text, start_frame = 1, end_frame = 2}
        end
        function replace(needle, replacement)
            current_search_query = needle
            inputs.FindInput.Text, inputs.ReplaceInput.Text = needle, replacement
            do_replace()
            report = window
        end
        function open_review()
            report:click("BatchRevertBtn")
            dialog = window
            tree = dialog:get("BatchReviewTree")
            items = tree.items
        end
        function apply()
            dialog:click("BatchReviewConfirmBtn")
            assert(not dialog.visible)
        end
        function other_tool()
            report_helpers.show_batch_result_report("其他工具", {
                report_helpers.format_batch_change_report_line(1, "原文", "新文", {row_id = "1"}),
                report_helpers.format_batch_change_report_line(2, "1", "2", {
                    row_id = "2", revert_kind = "end_frame", original_end_frame = 1})
            }, 2)
            report = window
        end
    ''')
    return run_lua


def test_review_one_of_two_occurrences_and_reopen_report(review):
    review('''
        local original = "以及四k一百二十帧和二百四十帧的慢动作视频录制"
        current_rows = {row(210, "你可以在购买之前询问客服是否支持四k六十帧"), row(212, original)}
        replace("四", "4")
        assert(#visible == 0 and status:find("3 处，涉及 2 条"))
        open_review()
        assert(#items == 3 and tree.headers[1] == "保留")
        assert(items[2].Text[1] == "212" and items[2].Text[2] == "1 / 2")
        assert(items[3].Text[2] == "2 / 2" and items[3].Text[0] == "☑")
        assert(items[2].Text[3]:find("以及【四 → 4】k", 1, true))
        assert(items[3].Text[3]:find("二百【四 → 4】十帧", 1, true))
        dialog:toggle(3)
        local active_dialog = dialog
        open_review()
        assert(dialog == active_dialog, "only one review should edit a report at a time")
        assert(items[3].Text[0] == "☐" and current_rows[2].text:find("二百4十"))
        apply()
        local expected = "以及4k一百二十帧和二百四十帧的慢动作视频录制"
        assert(current_rows[2].text == expected and current_rows[1].text:find("支持4k六十帧"))
        assert(#visible == 1 and visible[1] == current_rows[2])
        assert(visible[1].display_text:find(expected, 1, true))
        assert(status:find("已保留 2 处替换，已撤销 1 处"))
        assert(report:get("ReportContent").HTML:find("保留 1 处，已撤销 1 处"))
        open_review()
        assert(items[2].Text[0] == "☑" and items[3].Text[0] == "☐")
        dialog:click("BatchReviewUnselectAllBtn")
        dialog:click("BatchReviewCloseBtn")
        open_review()
        assert(items[2].Text[0] == "☑" and items[3].Text[0] == "☐")
        assert(#undo_stack == 1)
        perform_undo()
        assert(current_rows[2].text == original and current_rows[1].text:find("支持四k六十帧"))
        perform_redo()
        assert(current_rows[2].text == expected)
    ''')


def test_mixed_case_deletion_and_literal_replacement(review):
    review(r'''
        current_rows = {row(1, "aAAaAAaa")}
        replace("aa", "AA")
        open_review()
        assert(#items == 3, "unchanged literal AA must not get a checkbox")
        dialog:click("BatchReviewUnselectAllBtn")
        dialog:toggle(2)
        apply()
        assert(current_rows[1].text == "aAAAAAaa")
        open_review()
        dialog:click("BatchReviewSelectAllBtn")
        apply()
        assert(current_rows[1].text == "AAAAAAAA")
        open_review()
        dialog:click("BatchReviewUnselectAllBtn")
        apply()
        assert(current_rows[1].text == "aAAaAAaa")

        current_rows = {row(1, "甲XxX乙\nx")}
        replace("x", "")
        open_review()
        assert(#items == 4 and items[2].Text[3]:find("删除"))
        dialog:toggle(2)
        dialog:toggle(4)
        apply()
        assert(current_rows[1].text == "甲x乙\nx")

        current_rows = {row(1, "📷[A.b][a.b]原%1")}
        replace("[a.b]", " %1%% ")
        open_review()
        dialog:toggle(1)
        apply()
        assert(current_rows[1].text == "📷[A.b] %1%% 原%1")
    ''')


def test_review_does_not_overwrite_new_edits_or_reloaded_rows(review):
    review('''
        current_rows = {row(1, "四四"), row(2, "四"), row(3, "四")}
        replace("四", "4")
        open_review()
        dialog:click("BatchReviewUnselectAllBtn")
        current_rows[1].text = "后续手动编辑"
        current_rows[2] = row(2, "4")
        apply()
        assert(current_rows[1].text == "后续手动编辑" and current_rows[2].text == "4")
        assert(current_rows[3].text == "四" and status:find("跳过 2 条"))
    ''')


def test_report_highlights_the_exact_deletion_when_neighbors_are_identical(review):
    review('''
        current_rows = {row(1, "甲四四乙")}
        replace("四", "")
        open_review()
        dialog:toggle(2)
        apply()
        assert(current_rows[1].text == "甲四乙")
        local html = report:get("ReportContent").HTML
        assert(html:find(">四</span><span style='color:#D6DDE7;'>四乙</span>", 1, true),
            "the first 四 was deleted, the second was restored")
    ''')


def test_preview_only_and_whole_row_tools(review):
    review('''
        current_rows, subtitle_data_map = {}, {node = row(1, "四四")}
        subtitle_data_map.node.id = nil
        replace("四", "4")
        open_review()
        dialog:toggle(1)
        apply()
        assert(subtitle_data_map.node.text == "四4" and updated_nodes.node:find("四4"))

        current_rows = {row(1, "新文"), row(2, "另一条")}
        other_tool()
        open_review()
        assert(#items == 2 and tree.headers[3] == "原句" and items[1].Text[3] == "新文")
        dialog:click("BatchReviewUnselectAllBtn")
        apply()
        assert(current_rows[1].text == "原文" and current_rows[2].end_frame == 1)
    ''')
