"""Exercise cross-timeline subtitle reads and navigation with Resolve's Lua runtime."""
from pathlib import Path

from test_normalize_length_options import run_lua


SOURCE = (Path(__file__).resolve().parents[1] / "SubFix.lua").read_text()


def section(start, end):
    pos = SOURCE.index(start)
    return SOURCE[pos:SOURCE.index(end, pos)]


def test_selected_timelines_all_tracks_literal_query_and_partial_failure(run_lua):
    functions = (
        section("local function get_subtitle_track_type_and_count(", "local function get_subtitle_track_items(")
        + section("function timecode_to_frame_count(", "function resolve_subtitle_navigation_timecode(")
        + section("SUBFIX_TIMELINE_SEARCH = {}", "function SUBFIX_TIMELINE_SEARCH.open(")
    )
    run_lua("local parse_fps = tonumber\n" + functions + '''
        local function clip(name, frame)
            return {GetName = function() return name end, GetStart = function() return frame end}
        end
        local function entry(tracks, origin, tc, fps)
            return {label = "同名时间线", timeline = {
                GetTrackCount = function() return #tracks end,
                GetItemListInTrack = function(_, _, index) return tracks[index] end,
                GetStartFrame = function() return origin end,
                GetStartTimecode = function() return tc end,
                GetSetting = function() return fps end,
            }}
        end
        local a = entry({{clip("用 A.B 拍摄", 100), clip("aXb", 101)}, {clip("a.b", 130)}},
            100, "01:00:00:00", 30)
        local broken = entry({false}, 0, "00:00:00:00", 25)
        local b = entry({{}, {clip("另一句 a.B", 1800)}}, 0, "00:00:00;00", 29.97)
        local empty = entry({}, 0, "00:00:00:00", 24)
        local excluded = entry({{clip("A.B", 0)}}, 0, "00:00:00:00", 24)
        local visits, results = {}, {}
        local failed = SUBFIX_TIMELINE_SEARCH.scan({a, broken, b, empty}, "a.B", results,
            function(_, entry) visits[entry] = true end)
        assert(failed == 1 and #results == 3)
        assert(visits[a] and visits[b] and visits[empty] and not visits[excluded])
        assert(results[1].entry == a and results[1].text == "用 A.B 拍摄")
        assert(results[2].track == 2 and results[2].text == "a.b")
        assert(results[3].entry == b and results[3].text == "另一句 a.B")
    ''')


def test_jump_protects_preview_and_checks_project_and_clip_before_switch(run_lua):
    jump = section("    local function jump(hit, confirmed)", "    dialog.On.Hits.ItemDoubleClicked")
    run_lua('''
        local widgets = {ConfirmJump = {}, Status = {}}
        local owner, pending_jump = {}, nil
        local active, active_project, refreshes, tc = {}, nil, 0, nil
        local project = {GetCurrentTimeline = function() return active end,
            SetCurrentTimeline = function(_, t) active = t; return true end}
        local function current_project() return active_project end
        local function same_object(a,b) return a == b end
        local function refresh_subtitles(w) assert(w == owner); refreshes = refreshes + 1 end
        local function resolve_subtitle_navigation_timecode(row, timeline)
            assert(row.start_frame == 42 and row.fps == 25); return "01:00:00:17"
        end
        local parse_fps = tonumber
        local target = {GetSetting = function() return "25" end, SetCurrentTimecode = function(_, value) tc = value; return true end}
        local original = active
        local name = "台词"
        local hit = {entry = {timeline = target, label = "02 · B"}, text = name,
            clip = {GetName = function() return name end, GetStart = function() return 42 end}}
        local undo_stack, redo_stack, PendingChanges = {1}, {}, {}
        local PREVIEW_SOURCE_HISTORY, current_preview_source = "history", "timeline"
    ''' + jump + '''
        jump(hit, false)
        assert(active == original and tc == nil and not widgets.ConfirmJump.Visible)
        active_project = project
        jump(hit, false)
        assert(pending_jump == hit and widgets.ConfirmJump.Visible and refreshes == 0)
        name = "已修改"
        jump(hit, true)
        assert(active == original and tc == nil)
        name = hit.text
        jump(hit, true)
        assert(active == target and tc == "01:00:00:17" and refreshes == 1)
        jump(hit, false)
        assert(not widgets.ConfirmJump.Visible and refreshes == 1)
    ''')


def test_delayed_checkbox_events_only_cancel_when_scope_actually_changes(run_lua):
    actions = section("    local searched_query, searched_scope", "    register_ui_timer(timer, function()")
    run_lua('''
        local project = {}
        local function current_project() return project end
        local function same_object(a,b) return a == b end
        local function trim(s) return s:match("^%s*(.-)%s*$") end
        local widgets = {Search = {}, Query = {Text = "词"}, Status = {}}
        local function entry(state) return {node = {CheckState = {[0] = state}}} end
        local entries = {entry("Checked"), entry("Unchecked")}
        local function remember_selection() end
        local results, page, worker = {}, 1, nil
        local function render() end
        local function stop() worker = nil end
        local timer = {Start = function() end}
    ''' + actions + '''
        start()
        local job = worker
        assert(job)
        changed()
        assert(worker == job)
        entries[1].node.CheckState[0] = "Unchecked"
        entries[2].node.CheckState[0] = "Checked"
        changed()
        assert(not worker and #results == 0)
        start()
        assert(worker)
        widgets.Query.Text = "新词"
        changed()
        assert(not worker)
        entries[2].node.CheckState[0] = "Unchecked"
        start()
        assert(not worker and widgets.Status.Text == "请至少勾选一条时间线。")
    ''')


def test_filter_timeline_names_keeps_hidden_selections_and_bulk_actions_local(run_lua):
    filter_names = section("    local last_filter", "    local results, page, page_size")
    selected_entries = section("    local function selected_entries()", "    local function changed()")
    check_all = section("    local function check_all(value)", "    dialog.On.TimelineFilter")
    run_lua('''
        local function trim(s) return s:match("^%s*(.-)%s*$") end
        local widgets = {TimelineFilter = {Text = ""}, All = {}, None = {}}
        local scope = {
            Clear = function() end, NewItem = function() return {Text = {}, CheckState = {}} end,
            AddTopLevelItem = function() end, SetHeaderLabels = function() end
        }
        local entries = {
            {label = "1 · 访谈", search_name = "访谈", checked = true},
            {label = "2 · Cut.A", search_name = "cut.a"},
            {label = "3 · Cut.A", search_name = "cut.a"},
            {label = "4 · CutXA", search_name = "cutxa"}
        }
    ''' + filter_names + selected_entries + check_all + '''
        widgets.TimelineFilter.Text = " CUT.A "
        filter_timelines()
        assert(not entries[1].node and not entries[4].node)
        assert(entries[2].node and entries[3].node)
        check_all("Checked")
        assert(#selected_entries() == 3)
        widgets.TimelineFilter.Text = "访"
        filter_timelines()
        check_all("Unchecked")
        assert(#selected_entries() == 2)
        widgets.TimelineFilter.Text = "无匹配"
        filter_timelines()
        assert(not widgets.All.Enabled and not widgets.None.Enabled)
        check_all("Unchecked")
        assert(#selected_entries() == 2)
        widgets.TimelineFilter.Text = ""
        filter_timelines()
        assert(entries[1].node.CheckState[0] == "Unchecked")
        assert(entries[2].node.CheckState[0] == "Checked" and entries[3].node.CheckState[0] == "Checked")
        assert(widgets.All.Enabled and entries[4].node)
    ''')


def test_group_disclosure_reflows_pages_and_jumps_only_to_subtitles(run_lua):
    grouping = section("    local groups, page_groups", "    local function stop()")
    run_lua('''
        local a, b = {label = "访谈"}, {label = "访谈"}
        local results = {}
        for i = 1, 7 do
            results[i] = {entry = i <= 5 and a or b, track = 1, text = "字幕" .. i}
        end
        local page, page_size = 1, 3
        local widgets = {ConfirmJump = {}, Page = {}, Prev = {}, Next = {}}
        local dialog = {On = {Hits = {}}}
        local function get_tree_event_value(ev) return ev.item end
        local hits = {}
        function hits:Clear() self.items = {} end
        function hits:NewItem()
            return {Text = {}, children = {},
                Parent = function(self) return self.parent end,
                IndexOfChild = function(self, child) return child.index end,
                AddChild = function(self, child)
                    child.index, child.parent = #self.children, self
                    table.insert(self.children, child)
                end}
        end
        function hits:AddTopLevelItem(item)
            item.index = #self.items; table.insert(self.items, item)
        end
        function hits:IndexOfTopLevelItem(item) return item.parent and -1 or item.index end
    ''' + grouping + '''
        render()
        assert(#hits.items == 2 and not hits.items[1].Expanded and not hits.items[2].Expanded)
        assert(widgets.Page.Text == "1 / 1")
        dialog.On.Hits.ItemClicked({item = hits.items[2]})
        assert(hits.items[2].Expanded)
        dialog.On.Hits.ItemExpanded()
        assert(not hits.items[1].Expanded and hit_for_node(hits.items[2].children[2]) == results[7])
        hits.items[1].Expanded = true; dialog.On.Hits.ItemExpanded()
        assert(#hits.items == 1 and hits.items[1].Expanded and widgets.Page.Text == "1 / 3")
        assert(hits.items[1].Text[1] == "5 条字幕" and not hit_for_node(hits.items[1]))
        page = 2; render()
        assert(#hits.items == 2 and hit_for_node(hits.items[1].children[2]) == results[5])
        assert(hit_for_node(hits.items[2].children[1]) == results[6])
        hits.items[1].Expanded = false; dialog.On.Hits.ItemCollapsed()
        assert(page == 1 and not widgets.Next.Enabled and not hits.items[1].Expanded)
        assert(hit_for_node(hits.items[2].children[2]) == results[7])
        hits.items[1].Expanded = true; dialog.On.Hits.ItemExpanded()
        assert(page == 1 and widgets.Next.Enabled and hit_for_node(hits.items[1].children[3]) == results[3])
        results = {}; render()
        assert(#hits.items == 0 and widgets.Page.Text == "")
        results = {{entry = a, track = 2, text = "甲"}, {entry = a, track = 1, text = "乙"}}
        render()
        assert(not hits.items[1].Expanded and not widgets.Next.Enabled)
        hits.items[1].Expanded = true; dialog.On.Hits.ItemExpanded()
        assert(hit_for_node(hits.items[1].children[2]) == results[2])
        dialog.On.Hits.ItemClicked({item = hits.items[1].children[2]})
        assert(hits.items[1].Expanded)
        dialog.On.Hits.ItemClicked({item = hits.items[1]})
        assert(not hits.items[1].Expanded)
        dialog.On.Hits.ItemCollapsed()
        assert(not hit_for_node(hits.items[1].children[2]))
    ''')


def test_selection_memory_round_trips_per_project_and_preserves_empty(run_lua, tmp_path):
    (tmp_path / "timeline-search").mkdir()
    run_lua('''
        SUBFIX_TIMELINE_SEARCH = {}
        SUBFIX_SUBTITLE_FADES = {item_id = function(project) return project.id end}
        local original_getenv = os.getenv
        os.getenv = function(key)
            if key == "SUBFIX_DATA_ROOT" then return [=[''' + str(tmp_path) + ''']=] end
            return original_getenv(key)
        end
        bmd = {createdir = function() end, createuuid = function() return "test" end}
    ''' + section("local function json_escape_string(", "AI_PROVIDER_DEFS =")
        + section("local function read_text_file(", "function file_exists(")
        + section("function join_path(", "function ensure_backup_directory(")
        + section("function SUBFIX_TIMELINE_SEARCH.selection_memory(", "function SUBFIX_TIMELINE_SEARCH.open(")
        + '''
        local a, b = {id = "project1"}, {id = "project2"}
        local load = SUBFIX_TIMELINE_SEARCH.selection_memory
        local initial, save = load(a)
        assert(initial == nil and save({{id="t2"},{id="t1"}}))
        local selected, save_again = load(a)
        assert(selected.t1 and selected.t2 and not selected.t3)
        assert(load(b) == nil)
        local _, save_b = load(b)
        assert(save_b({{id="other"}}))
        assert(not save_again({{id="t1"}, {}}) and load(a).t2)
        assert(save_again({}))
        local empty = load(a)
        assert(next(empty) == nil and load(b).other)
    ''')
