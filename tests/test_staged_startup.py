"""Drive the complete startup script in Resolve LuaJIT with a deterministic event queue."""

import json
from pathlib import Path

import pytest

from test_normalize_length_options import run_lua


SOURCE = (Path(__file__).resolve().parents[1] / "SubFix.lua").read_text(encoding="utf-8").split("\n", 1)[1]


@pytest.fixture
def startup(run_lua, tmp_path):
    run_lua("cache_home = " + json.dumps(str(tmp_path), ensure_ascii=False))
    run_lua('''
        print = function() end
        local real_io = io
        function enable_cache()
            resolve.GetUniqueId = function() return project_key or "project" end
            os.getenv = function(name) if name == "HOME" then return cache_home end end
            io.open = function(path, mode)
                if path:sub(1,#cache_home+1)==cache_home.."/" then return real_io.open(path, mode) end
            end
            io.popen = function(cmd, mode)
                if cmd:find(cache_home,1,true) and cmd:find("/usr/bin/mktemp",1,true) then
                    return real_io.popen(cmd, mode)
                end
            end
        end
        io, os.execute = {open = function() return nil end}, nil
        widgets, now, read_names, read_ids, read_starts = {}, 0, 0, 0, 0
        local function handlers()
            return setmetatable({}, {__index = function(t, k) t[k] = {}; return t[k] end})
        end
        local window = {On = handlers(), Geometry = {0,0,435,382}, Resize = function() end,
            Find = function(_, id) return widgets[id] end,
            Show = function()
                shows = (shows or 0) + 1
                rows_at_show = #widgets.MiniSubtitleTree.items
                reads_at_show = read_starts
                status_at_show = widgets.MiniLoadStatusLabel.Text
            end, Hide = function() end}
        local ui = setmetatable({}, {__index = function(_, kind)
            return function(_, attrs)
                if type(attrs) ~= "table" or not attrs.ID then return attrs end
                widgets[attrs.ID] = attrs
                if kind == "Timer" then
                    function attrs:Start()
                        if fail_timer then error("timer stopped") end
                        self.pending = true
                    end
                    function attrs:Stop() self.pending = false end
                elseif kind == "Tree" then
                    attrs.items, attrs.ColumnWidth = {}, {}
                    function attrs:Clear() self.items = {} end
                    function attrs:NewItem() return {Text={}} end
                    function attrs:AddTopLevelItem(item) table.insert(self.items,item) end
                end
                return attrs
            end
        end})
        fusion = {UIManager = ui}
        bmd = {gettime = function() return now end,
            UIDispatcher = function() return {On = handlers(), AddWindow = function() return window end} end}
        local function delay() now = now + 0.0004 end
        function track(n)
            local items = {}
            for i=1,n do
                items[i] = {
                    GetStart = function() delay(); read_starts = read_starts+1; return i*10 end,
                    GetEnd = function() delay(); return i*10+8 end,
                    GetUniqueId = function() delay(); read_ids=read_ids+1; return "id"..i end,
                    GetName = function()
                        if fail_at == i then error("removed") end
                        delay()
                        read_names = read_names + 1
                        return i==120 and "Late [MATCH]" or "字幕"..i
                    end
                }
            end
            return items
        end
        tracks = {track(128),track(3)}
        timeline = {uid="source",
            GetUniqueId=function(self) return self.uid end, GetSetting=function() return "24" end,
            GetStartFrame=function() return 0 end, GetEndFrame=function() return 2000 end,
            GetMarkInOut=function() return marks end, GetTrackCount=function() return #tracks end,
            GetItemListInTrack=function(_, _, index) return tracks[index] end}
        resolve = {GetProjectManager = function(self) return self end,
            GetCurrentProject = function(self) return self end, GetCurrentTimeline = function() return timeline end}
    ''')

    def run(case, *, before_start=None):
        # Individual timer tests arrange their data after initialization. Boot tests
        # prepare the host up front and execute the actual production entry point.
        source = SOURCE
        if before_start is None:
            source = source.rsplit("-- ========== 启动 ==========", 1)[0] + "\nSEARCH_VIEW.start_loading()\n"
        else:
            run_lua(before_start)
        run_lua(source + '''
            function verify_startup()
                local timer, tree = startup_refresh_timer, widgets.MiniSubtitleTree
                local function load_status()
                    return (widgets.MiniLoadStatusLabel.Text:gsub("<[^>]+>", ""))
                end
                local function tick()
                    assert(timer.pending, "startup timer not scheduled")
                    timer.pending = false
                    disp.On.Timeout({who=timer.ID})
                end
                local function finish()
                    for i=1,100 do if not timer.pending then break end; tick() end
                    assert(not SEARCH_VIEW.startup and not timer.pending)
                    assert(widgets.MiniMultiSearchBtn.Enabled)
                end
                local function search(text)
                    widgets.MiniSearchBox.Text = text
                    mini_win.On.MiniSearchBox.TextChanged({Text=text})
                end
                local function reopen(stop_at_preview)
                    current_rows, current_selected_row_id = {}, nil
                    current_search_query, widgets.MiniSearchBox.Text = "", ""
                    set_subtitle_loaded_state(false,mini_win)
                    widgets.MiniLoadStatusLabel.Text = status_at_show
                    read_names, read_starts, read_ids = 0, 0, 0
                    SEARCH_VIEW.start_loading()
                    tick()
                    if not stop_at_preview and SEARCH_VIEW.startup and SEARCH_VIEW.startup.cache_preview then tick() end
                end
                local function visible_count()
                    local count = 0
                    for _, node in ipairs(tree.items) do
                        if not node.Hidden then count = count + 1 end
                    end
                    return count
                end
        ''' + case + '''
            end
            verify_startup()
        ''')

    return run


def test_first_screen_search_and_navigation_before_editing(startup):
    startup('''
        tick()
        assert(#tree.items==14 and read_names==14 and read_ids==14)
        assert(not widgets.MiniMultiSearchBtn.Enabled)
        assert(not is_subtitle_loaded and #current_rows==0)
        assert(not tree.items[1].Text[0] or tree.items[1].Text[0]=="")
        search("[match]")
        while not SEARCH_VIEW.startup.text_ready do tick() end
        assert(read_names==128 and read_ids==15 and #tree.items==1)
        assert(tree.items[1].Text[1]:find("Late [MATCH]",1,true))
        local clicked = {item=tree.items[1],column=0}
        mini_win.On.MiniSubtitleTree.ItemClicked(clicked)
        assert(not preview_edit_window)
        local jumped
        go_to_subtitle = function(_,row) jumped = row.start_frame end
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked(clicked)
        assert(jumped==1200)
        search("字幕5")
        tick()
        assert(#tree.items==11)
        search("")
        tick()
        assert(#tree.items==14 and not is_subtitle_loaded)
        search("late")
        finish()
        assert(#current_rows==128 and is_subtitle_loaded and visible_count()==1)
        assert(tree.items[1].Text[0]:find("✎") and read_names==128 and read_ids==128 and read_starts==128)
        assert(current_rows[120].source_subtitle_id=="id120" and current_rows[120].target_abs_frame==1204)
    ''')


def test_selection_search_and_deferred_full_window(startup):
    startup('''
        marks={video={["in"]=400,["out"]=850}}
        tick()
        local opened=0
        open_full_window = function()
            assert(not SEARCH_VIEW.startup and #current_rows==45 and is_subtitle_loaded)
            opened=opened+1
        end
        mini_win.On.MiniOpenFullBtn.Clicked({})
        mini_win.On.MiniOpenFullBtn.Clicked({})
        assert(opened==0 and load_status()=="🟠 准备中")
        while not SEARCH_VIEW.startup.preview_query do tick() end
        local first = subtitle_data_map[tree.items[1]]
        assert(first.index==1 and first.start_frame==400 and first.source_subtitle_id=="id40")
        search("late")
        finish()
        assert(opened==1 and visible_count()==0 and read_names==45 and read_ids==45)
        assert(current_rows[1].source_subtitle_id=="id40" and current_rows[45].start_frame==840)
    ''')


def test_track_switch_and_queued_timer_cannot_restore_partial_results(startup):
    startup('''
        tick()
        assert(#tree.items==14)
        mini_win.On.MiniTrackSpinUp.Clicked({})
        disp.On.Timeout({who=timer.ID})
        finish()
        assert(#current_rows==3 and #tree.items==3 and current_track==2 and read_names==17)
    ''')


def test_reordered_track_has_identical_timing_and_ids_after_refresh(startup):
    startup('''
        tracks[1][2],tracks[1][125]=tracks[1][125],tracks[1][2]
        finish()
        local staged = current_rows
        mini_win.On.MiniRefreshBtn.Clicked({})
        assert(#staged==128 and #current_rows==128)
        for i,row in ipairs(current_rows) do
            assert(staged[i].source_subtitle_id=="id"..i and staged[i].source_index==nil)
            for key,value in pairs(row) do assert(staged[i][key]==value,key) end
        end
    ''')


@pytest.mark.parametrize("interrupt", ['timeline.uid="different"', "fail_at=55"])
def test_changed_timeline_or_removed_clip_discards_staging(startup, interrupt):
    startup('''
        tick()
    ''' + interrupt + '''
        finish()
        assert(#current_rows==0 and #tree.items==0 and not is_subtitle_loaded)
        assert(load_status()=="")
        assert(widgets.MiniSubtitlePlaceholderLabel.Text:find("刷新"))
    ''')


def test_closing_stops_pending_timer(startup):
    startup('''
        tick()
        kill_normalize_background_process = function() end
        mini_win.On[WINDOW_META.mini_window_id].Close({})
        disp.On.Timeout({who=timer.ID})
        assert(not timer.pending and not SEARCH_VIEW.startup and read_names==14 and #current_rows==0)
    ''')


@pytest.mark.parametrize("count", [0, 12, 128])
def test_empty_short_and_timer_failure(startup, count):
    startup(f'tracks[1] = track({count})\n' + '''
        fail_timer=true
        tick()
        finish()
        assert(#current_rows==#tracks[1] and #tree.items==#tracks[1])
        assert(is_subtitle_loaded == (#tracks[1]>0))
        if #tracks[1]==0 then assert(widgets.MiniGenerateSelectionSubtitlesBtn.Enabled) end
    ''')


def test_cache_can_find_late_rows_immediately_and_defers_live_ids(startup, tmp_path):
    startup('''
        enable_cache()
        finish()
        assert(read_ids==0 and SEARCH_VIEW.resolve_source_ids)
        assert(prepare_mutation_snapshot("first edit") and read_ids==128)
        assert(current_rows[120].source_subtitle_id=="id120")
        local writes = 0
        local popen = io.popen
        io.popen = function(...) writes=writes+1; return popen(...) end
        reopen()
        assert(SEARCH_VIEW.startup.text_ready and not is_subtitle_loaded)
        assert(#tree.items==14 and read_names==14 and read_starts==14 and read_ids==0)
        search("[match]")
        tick()
        assert(read_names<120 and #tree.items==1)
        local clicked = {item=tree.items[1],column=0}
        mini_win.On.MiniSubtitleTree.ItemClicked(clicked)
        assert(not preview_edit_window)
        local jumped
        go_to_subtitle = function(_,row) jumped = row.start_frame end
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked(clicked)
        assert(jumped==1200)
        finish()
        assert(read_names==128 and read_starts==128 and read_ids==0 and writes==0)
        assert(#current_rows==128 and visible_count()==1 and is_subtitle_loaded)
        assert(prepare_mutation_snapshot("test"))
        assert(current_rows[120].source_subtitle_id=="id120" and read_ids==128)
        assert(not SEARCH_VIEW.resolve_source_ids and prepare_mutation_snapshot("test") and read_ids==128)
    ''')
    cache, = tmp_path.rglob("*.v1")
    assert cache.stat().st_mode & 0o777 == 0o600
    ref = cache.with_name("recent.ref")
    assert ref.read_text() == cache.name
    assert ref.stat().st_mode & 0o777 == 0o600


def test_cache_checks_text_timing_and_identity_even_if_count_is_unchanged(startup):
    startup(r'''
        enable_cache()
        finish()
        local changed = "修改\n第二行\t尾部 "
        tracks[1][120].GetName = function() return changed end
        tracks[1][120].GetStart = function() return 1202 end
        tracks[1][120].GetEnd = function() return 1209 end
        tracks[1][3].GetUniqueId = function() read_ids=read_ids+1; return "replacement" end
        reopen()
        search("[match]")
        tick()
        assert(#tree.items==0)
        search("修改")
        finish()
        local row=current_rows[120]
        assert(visible_count()==1 and row.text==changed and row.start_frame==1202 and row.end_frame==1209)
        assert(row.target_abs_frame==1205)
        SEARCH_VIEW.resolve_source_ids()
        assert(current_rows[3].source_subtitle_id=="replacement")
        reopen()
        search("第二行")
        tick()
        assert(#tree.items==1 and subtitle_data_map[tree.items[1]].text==changed)
        finish()
        mini_win.On.MiniRefreshBtn.Clicked({})
        assert(read_ids==128 and not SEARCH_VIEW.resolve_source_ids)
    ''')


@pytest.mark.parametrize("change", [
    'project_key="different"', 'timeline.uid="different"', 'tracks[1]=track(127)',
    'timeline.GetSetting=function() return "25" end', 'timeline.GetStartFrame=function() return 10 end',
    'tracks[2]=track(128); current_track=2', 'marks={video={["in"]=100,["out"]=800}}',
])
def test_cache_skips_unrelated_or_incompatible_snapshots(startup, change):
    startup('''
        enable_cache()
        finish()
    ''' + change + '''
        reopen()
        assert(not SEARCH_VIEW.startup.text_ready)
        finish()
        assert(read_ids==0 and SEARCH_VIEW.resolve_source_ids)
        SEARCH_VIEW.resolve_source_ids()
        assert(is_subtitle_loaded and read_ids==#current_rows)
    ''')


def test_cached_range_tracks_clips_moving_in_and_out(startup):
    startup('''
        enable_cache()
        marks={video={["in"]=400,["out"]=850}}
        finish()
        tracks[1][40].GetStart=function() return 390 end
        tracks[1][40].GetEnd=function() return 398 end
        tracks[1][85].GetStart=function() return 849 end
        reopen()
        assert(SEARCH_VIEW.startup.text_ready and subtitle_data_map[tree.items[1]].text=="字幕41")
        finish()
        assert(#current_rows==45 and read_names==45 and current_rows[45].text=="字幕85")
        assert(current_rows[1].index==1 and current_rows[1].text=="字幕41")
        marks.video["in"]=410
        reopen()
        assert(not SEARCH_VIEW.startup.text_ready)
        finish()
    ''')


@pytest.mark.parametrize("interrupt", ['timeline.uid="different"', 'project_key="different"', "fail_at=55"])
def test_interrupted_cached_startup_discards_partial_results(startup, interrupt):
    startup('''
        enable_cache()
        finish()
        reopen()
        assert(SEARCH_VIEW.startup.text_ready)
    ''' + interrupt + '''
        finish()
        assert(not is_subtitle_loaded and #current_rows==0 and #tree.items==0)
        assert(not SEARCH_VIEW.resolve_source_ids)
    ''')


def test_broken_cache_and_failed_write_fall_back_to_live_rows(startup):
    startup('''
        enable_cache()
        finish()
        local real_open = io.open
        io.open = function(path,mode)
            if mode=="rb" then
                local file = assert(real_open(path,mode))
                local truncated = file:read("*a"):sub(1,-3)
                file:close()
                return {read=function() return truncated end, close=function() end}
            end
            return real_open(path,mode)
        end
        io.popen = function() error("read only") end
        reopen()
        assert(not SEARCH_VIEW.startup.text_ready)
        finish()
        assert(is_subtitle_loaded and #current_rows==128 and read_ids==0)
        SEARCH_VIEW.resolve_source_ids()
        assert(read_ids==128)
    ''')


def test_cache_checks_live_jump_position_and_does_not_expire_by_age(startup):
    startup('''
        enable_cache()
        finish()
        local original_time = os.time
        os.time = function() return original_time() + 365*86400 end
        tracks[1][120].GetStart=function() return 1201 end
        tracks[1][120].GetEnd=function() return 1207 end
        reopen()
        assert(SEARCH_VIEW.startup.text_ready)
        search("[match]")
        tick()
        local jumped
        go_to_subtitle = function(_,row) jumped = row.start_frame end
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked({item=tree.items[1],column=0})
        assert(jumped==1201)
        finish()
        assert(current_rows[120].start_frame==1201 and current_rows[120].end_frame==1207)
        reopen()
        local saved=SEARCH_VIEW.subtitle_cache(resolve,timeline,1,24,0,build_default_work_scope(),128).load()
        assert(saved[120].start_frame==1201 and saved[120].end_frame==1207)
        finish()
    ''')


def test_manual_refresh_supersedes_stale_cached_search(startup):
    startup('''
        enable_cache()
        finish()
        reopen()
        assert(SEARCH_VIEW.startup.text_ready)
        tracks[1][1].GetName = function() return "更新" end
        mini_win.On.MiniRefreshBtn.Clicked({})
        disp.On.Timeout({who=timer.ID})
        assert(not SEARCH_VIEW.startup and current_rows[1].text=="更新")
        assert(read_ids==128 and not SEARCH_VIEW.resolve_source_ids)
        reopen()
        assert(SEARCH_VIEW.startup.text_ready and subtitle_data_map[tree.items[1]].text=="更新")
        finish()
    ''')


def test_uncached_search_updates_while_reading_and_allows_live_jump(startup):
    startup('''
        tracks[1]=track(500)
        tick()
        assert(not SEARCH_VIEW.startup.text_ready and #tree.items==14)
        search("字幕7")
        tick()
        assert(read_names < 70 and #tree.items==1 and not is_subtitle_loaded)
        assert(subtitle_data_map[tree.items[1]].start_frame==70)
        search("[match]")
        tick()
        assert(#tree.items==0)
        while #tree.items==0 do tick() end
        assert(#tree.items==1 and read_names<500 and not SEARCH_VIEW.startup.text_ready)
        local jumped
        go_to_subtitle=function(_,row) jumped=row.start_frame end
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked({item=tree.items[1],column=0})
        assert(jumped==1200)
        search("字幕")
        tick()
        assert(#tree.items==30 and not is_subtitle_loaded)
        search("")
        tick()
        assert(#tree.items==14 and not is_subtitle_loaded)
        finish()
        assert(#current_rows==500 and is_subtitle_loaded and read_names==500 and read_ids==500)
        assert(read_starts==500)
    ''')


def test_query_typed_before_first_page_is_applied_immediately(startup):
    startup('''
        search("字幕1")
        tick()
        assert(not SEARCH_VIEW.startup.text_ready and read_names==14)
        assert(#tree.items==6 and subtitle_data_map[tree.items[1]].text=="字幕1")
        finish()
        assert(visible_count()==39 and read_names==128 and read_ids==128)
    ''')


def test_cached_search_can_still_preview_thirty_verified_rows(startup):
    startup('''
        enable_cache()
        finish()
        reopen()
        search("字幕")
        tick()
        assert(#tree.items==30 and read_ids==0)
        for i,item in ipairs(tree.items) do
            assert(subtitle_data_map[item].start_frame==10*i)
            assert(not item.Text[0] or item.Text[0]=="")
        end
        search("late")
        tick()
        assert(#tree.items==1 and subtitle_data_map[tree.items[1]].start_frame==1200)
        finish()
        assert(current_rows[120].text=="Late [MATCH]" and read_names==128 and read_starts==128)
    ''')


def test_partial_selection_search_can_be_cleared_before_first_page(startup):
    startup('''
        marks={video={["in"]=300,["out"]=900}}
        search("字幕31")
        tick()
        assert(read_names==3)
        tick()
        assert(#tree.items==1 and not SEARCH_VIEW.startup.text_ready)
        search("")
        tick()
        assert(#tree.items==14 and subtitle_data_map[tree.items[1]].start_frame==300)
        finish()
        assert(#current_rows==60 and read_names==60 and read_ids==60)
    ''')


def test_cached_page_precedes_slow_track_fetch_and_only_live_rows_can_jump(startup):
    startup('''
        enable_cache()
        finish()
        local reads, jumped = 0, nil
        timeline.GetItemListInTrack=function(_,_,index)
            reads=reads+1
            now=now+0.25
            return tracks[index]
        end
        go_to_subtitle=function(_,row) jumped=row.start_frame end
        tracks[1][1].GetName=function() return "改后的内容" end
        tracks[1][1].GetStart=function() return 11 end
        reopen(true)
        local job = SEARCH_VIEW.startup
        assert(job.cache_preview and not job.text_ready and reads==0)
        assert(#tree.items==14 and read_names==0 and read_starts==0 and read_ids==0)
        assert(load_status()=="🟠 准备中")
        assert(not is_subtitle_loaded and #current_rows==0)
        local old = {item=tree.items[1],column=0}
        mini_win.On.MiniSubtitleTree.ItemClicked(old)
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked(old)
        assert(not jumped and not preview_edit_window and not current_selected_row_id)
        tick()
        assert(reads==1 and job.preview_ms-job.cache_ms>=250 and not job.cache_preview)
        assert(job.text_ready and subtitle_data_map[tree.items[1]].text=="改后的内容")
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked({item=tree.items[1],column=1})
        assert(jumped==11)
        finish()
        assert(current_rows[1].text=="改后的内容" and read_starts==127)
    ''')


def test_unchanged_preview_keeps_its_nodes_and_applies_search_during_handoff(startup):
    startup('''
        enable_cache()
        finish()
        reopen(true)
        local node=tree.items[1]
        tick()
        assert(tree.items[1]==node and subtitle_data_map[node].target_abs_frame==14)
        finish()
        reopen(true)
        search("[match]")
        tick()
        assert(#tree.items==1 and subtitle_data_map[tree.items[1]].start_frame==1200)
        finish()
        assert(visible_count()==1 and is_subtitle_loaded)
    ''')


@pytest.mark.parametrize("action", [
    'timeline.uid="switched"', 'project_key="switched"', 'tracks[1]=track(0)', 'fail_at=1',
])
def test_aborted_snapshot_never_becomes_editable(startup, action):
    startup('''
        enable_cache()
        finish()
        reopen(true)
        assert(SEARCH_VIEW.startup.cache_preview)
    ''' + action + '''
        finish()
        assert(not is_subtitle_loaded and #current_rows==0 and #tree.items==0)
        assert(not SEARCH_VIEW.resolve_source_ids)
    ''')


def test_deleted_rows_and_manual_refresh_replace_pending_snapshot(startup):
    startup('''
        enable_cache()
        finish()
        reopen(true)
        tracks[1]=track(6)
        finish()
        assert(#tree.items==6 and #current_rows==6 and read_ids==6)
        tracks[1]=track(128)
        reopen(true)
        mini_win.On.MiniRefreshBtn.Clicked({})
        disp.On.Timeout({who=timer.ID})
        assert(not SEARCH_VIEW.startup and read_ids==128 and is_subtitle_loaded)
    ''')


def _snapshot(tmp_path, timeline_id, project_id="project", track=1):
    directory = tmp_path / "Library" / "Caches" / "SubFix" / "SubtitleTracks"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{project_id.encode().hex()}-{timeline_id.encode().hex()}-{track}-full.v1"
    parts = ["SubFixSubs1\t128\t24\t0\tfull\t\t\n"]
    for index in range(1, 129):
        text = "Late [MATCH]" if index == 120 else f"字幕{index}"
        parts.append(f"{index} {index*10} {index*10+8} {len(text.encode())}\n{text}\n")
    path.write_text("".join(parts), encoding="utf-8")
    return path


def test_real_boot_opens_before_fetch_and_previews_before_first_timer(startup, tmp_path):
    _snapshot(tmp_path, "source")
    startup('''
        assert(shows==1 and rows_at_show==0 and reads_at_show==0 and #tree.items==14)
        local job=SEARCH_VIEW.startup
        assert(job.cache_preview and not job.text_ready and not is_subtitle_loaded)
        assert(#current_rows==0 and read_names==0)
        now=now+0.55
        tick()
        assert(job.text_ready and not job.cache_preview and job.preview_ms-job.cache_ms>=550)
        finish()
        assert(shows==1 and read_names==128 and read_starts==128)
    ''', before_start='enable_cache()')


@pytest.mark.parametrize("setup", [
    "timeline=nil", "tracks[1]=track(0)", "tracks[1]=track(3)",
    "fail_timer=true", "fail_at=1", "enable_cache()",
])
def test_real_boot_shows_exactly_once_with_or_without_content(startup, setup):
    startup('''
        assert(shows==1 and reads_at_show==0)
        finish()
        assert(shows==1)
        if not timeline or fail_at or #tracks[1]==0 then
            assert(not is_subtitle_loaded and #current_rows==0)
        else
            assert(is_subtitle_loaded and #current_rows==#tracks[1])
        end
    ''', before_start=setup)


def _with_other_cache(path):
    return f'''
        enable_cache()
        bmd.readdir=function() return {{{{Name={json.dumps(path.name)},WriteTime=10}}}} end
    '''


def test_duplicate_uses_candidates_only_after_live_checks_and_writes_own_snapshot(startup, tmp_path):
    other = _snapshot(tmp_path, "previous")
    previous = other.read_bytes()
    startup('''
        local job=SEARCH_VIEW.startup
        assert(shows==1 and rows_at_show==0 and not job.cache_preview)
        assert(job.related_index and job.text_ready and not is_subtitle_loaded)
        assert(#tree.items==14 and subtitle_data_map[tree.items[2]].text=="新版字幕")
        search("[match]")
        tick()
        assert(#tree.items==0)
        finish()
        assert(current_rows[120].text=="已改字" and current_rows[120].start_frame==1202)
        SEARCH_VIEW.resolve_source_ids()
        assert(current_rows[120].source_subtitle_id=="new-id")
        reopen(true)
        assert(SEARCH_VIEW.startup.cache_preview and subtitle_data_map[tree.items[2]].text=="新版字幕")
        finish()
    ''', before_start=_with_other_cache(other) + '''
        tracks[1][2].GetName=function() return "新版字幕" end
        tracks[1][120].GetName=function() return "已改字" end
        tracks[1][120].GetStart=function() return 1202 end
        tracks[1][120].GetUniqueId=function() return "new-id" end
    ''')
    assert other.read_bytes() == previous
    assert len(list(other.parent.glob("*.v1"))) == 2


@pytest.mark.parametrize("setup", [
    'project_key="other"', 'tracks[1]=track(127)', 'timeline.GetSetting=function() return "25" end',
    'tracks[1][64].GetName=function() return "不同" end',
    'tracks[1][96].GetEnd=function() return 969 end',
    'marks={video={["in"]=400,["out"]=850}}', 'bmd.readdir=function() error("offline") end',
])
def test_incompatible_project_candidates_fall_back_to_live_data(startup, tmp_path, setup):
    other = _snapshot(tmp_path, "previous")
    startup('''
        assert(shows==1 and rows_at_show==0)
        assert(not SEARCH_VIEW.startup.related_index and not SEARCH_VIEW.startup.cache_preview)
        finish()
        assert(is_subtitle_loaded and #current_rows>0)
        if not marks and #tracks[1]>=96 then
            assert(current_rows[64].text==tracks[1][64]:GetName())
            assert(current_rows[96].end_frame==tracks[1][96]:GetEnd())
        end
    ''', before_start=_with_other_cache(other) + setup)


def test_new_match_outside_sample_arrives_during_background_check(startup, tmp_path):
    other = _snapshot(tmp_path, "previous")
    startup('''
        assert(SEARCH_VIEW.startup.related_index)
        search("新结果")
        tick()
        while #tree.items==0 and SEARCH_VIEW.startup do tick() end
        assert(SEARCH_VIEW.startup and #tree.items==1 and not is_subtitle_loaded)
        assert(subtitle_data_map[tree.items[1]].start_frame==370)
        finish()
        assert(visible_count()==1 and current_rows[37].text=="新结果")
    ''', before_start=_with_other_cache(other) + '''
        tracks[1][37].GetName=function() return "新结果" end
    ''')


def _recent(tmp_path):
    cache = _snapshot(tmp_path, "source")
    cache.with_name("recent.ref").write_text(cache.name, encoding="ascii")
    return cache


@pytest.mark.parametrize("cache_mode", ["cold", "track", "recent"])
def test_mini_status_changes_only_once_during_startup(startup, tmp_path, cache_mode):
    if cache_mode == "recent":
        _recent(tmp_path)
    elif cache_mode == "track":
        _snapshot(tmp_path, "source")
    startup('''
        assert(status_at_show:gsub("<[^>]+>", "")=="🟠 准备中")
        assert(SEARCH_VIEW.startup)
        while SEARCH_VIEW.startup do
            assert(load_status()=="🟠 准备中")
            tick()
        end
        assert(is_subtitle_loaded and load_status()=="🟢 已完成")
        local get_items=timeline.GetItemListInTrack
        timeline.GetItemListInTrack=function(...)
            assert(load_status()=="🟠 准备中")
            return get_items(...)
        end
        mini_win.On.MiniRefreshBtn.Clicked({})
        assert(is_subtitle_loaded and load_status()=="🟢 已完成")
        timeline=nil
        mini_win.On.MiniRefreshBtn.Clicked({})
        assert(not is_subtitle_loaded and load_status()=="")
        assert(widgets.MiniSubtitlePlaceholderLabel.Text=="没有时间线")
    ''', before_start='enable_cache()')


def test_recent_boot_can_search_without_any_project_or_clip_access(startup, tmp_path):
    cache = _recent(tmp_path)
    startup('''
        local job=SEARCH_VIEW.startup
        assert(shows==1 and rows_at_show==14 and timer.pending and job.snapshot)
        assert(load_status()=="🟠 准备中" and widgets.MiniLoadStatusLabel.ToolTip:find("上次加载"))
        assert(not widgets.MiniMultiSearchBtn.Enabled)
        search("字幕")
        assert(#tree.items==30)
        search("no such line")
        assert(#tree.items==0 and load_status()=="🟠 准备中")
        search("")
        assert(#tree.items==14)
        search("  [mATch] ")
        assert(#tree.items==1 and subtitle_data_map[tree.items[1]].start_frame==1200)
        local node=tree.items[1]
        local jumped
        go_to_subtitle=function(_,row) jumped=row.start_frame end
        mini_win.On.MiniSubtitleTree.ItemClicked({item=node,column=0})
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked({item=node,column=1})
        assert(not jumped and not preview_edit_window and not current_selected_row_id)
        assert(project_reads==0 and read_starts==0 and read_names==0 and read_ids==0)
        assert(not is_subtitle_loaded and #current_rows==0 and not job.text_ready)
        sleeping=false
        tick()
        assert(job.snapshot and read_names==0 and project_reads==1)
        tick()
        assert(job.text_ready and not job.snapshot and not job.cache_preview)
        assert(job.preview_ms-job.cache_ms>=700 and read_names==1)
        assert(#tree.items==1 and tree.items[1]==node and timer.Interval==0)
        mini_win.On.MiniSubtitleTree.ItemDoubleClicked({item=node,column=1})
        assert(jumped==1200)
        finish()
        assert(is_subtitle_loaded and #current_rows==128 and visible_count()==1)
        assert(read_names==128 and read_starts==128)
    ''', before_start='''
        enable_cache()
        sleeping, project_reads = true, 0
        resolve.GetProjectManager=function(self)
            project_reads=project_reads+1
            assert(not sleeping, "project touched while asleep")
            now=now+0.7
            return self
        end
    ''')
    assert cache.with_name("recent.ref").read_text() == cache.name


def test_recent_search_reconciles_edited_text_and_new_hit(startup, tmp_path):
    cache = _recent(tmp_path)
    startup('''
        search("[match]")
        assert(#tree.items==1 and subtitle_data_map[tree.items[1]].start_frame==1200)
        tick()
        assert(#tree.items==0 and not SEARCH_VIEW.startup.snapshot)
        finish()
        assert(visible_count()==1 and current_rows[120].text=="已删除旧词")
        assert(current_rows[91].text=="新命中 [match]" and current_rows[91].start_frame==911)
        assert(current_search_query=="[match]" and is_subtitle_loaded)
    ''', before_start='''
        enable_cache()
        tracks[1][120].GetName=function() return "已删除旧词" end
        tracks[1][91].GetName=function() return "新命中 [match]" end
        tracks[1][91].GetStart=function() return 911 end
    ''')
    assert "已删除旧词" in cache.read_text() and "Late" not in cache.read_text()


@pytest.mark.parametrize("switch", [
    'project_key="other"', 'timeline.uid="other"', 'tracks[1]=track(110)',
    'marks={video={["in"]=400,["out"]=850}}',
    'timeline.GetSetting=function() return "25" end', 'timeline.GetStartFrame=function() return 10 end',
])
def test_recent_query_survives_scope_or_timeline_change(startup, tmp_path, switch):
    cache = _recent(tmp_path)
    startup('''
        search("[match]")
        assert(#tree.items==1 and rows_at_show==14)
        tick()
        assert(not SEARCH_VIEW.startup.snapshot and not SEARCH_VIEW.startup.cache_preview)
        assert(#tree.items==0 and not is_subtitle_loaded)
        finish()
        assert(current_search_query=="[match]" and visible_count()==1)
        assert(is_subtitle_loaded and current_rows[marks and 1 or 40].text=="当前 [match]")
    ''', before_start='enable_cache()\n' + switch + '''
        tracks[1][40].GetName=function() return "当前 [match]" end
        if tracks[1][120] then tracks[1][120].GetName=function() return "其他" end end
    ''')
    name = cache.with_name("recent.ref").read_text()
    assert "当前 [match]" in cache.with_name(name).read_text()


@pytest.mark.parametrize("fault", ["truncated", "wrong_track", "traversal", "wrong_scope", "unreadable"])
def test_bad_recent_reference_never_breaks_live_loading(startup, tmp_path, fault):
    cache = _recent(tmp_path)
    ref = cache.with_name("recent.ref")
    if fault == "truncated":
        cache.write_bytes(cache.read_bytes()[:-1])
    elif fault == "wrong_track":
        ref.write_text(_snapshot(tmp_path, "source", track=2).name)
    elif fault == "traversal":
        ref.write_text("../SubtitleTracks/" + cache.name)
    elif fault == "wrong_scope":
        other = cache.with_name(cache.name.replace("full", "range"))
        other.write_bytes(cache.read_bytes())
        ref.write_text(other.name)
    else:
        ref.write_text("aa-bb-1-full.v1")
    startup('''
        assert(shows==1 and rows_at_show==0)
        finish()
        assert(read_names==128 and #current_rows==128 and is_subtitle_loaded)
    ''', before_start='enable_cache()')
    assert ref.read_text() == cache.name


def test_recent_empty_track_clears_last_pointer_and_results(startup, tmp_path):
    cache = _recent(tmp_path)
    startup('''
        search("late")
        assert(#tree.items==1)
        finish()
        assert(#tree.items==0 and not is_subtitle_loaded and #current_rows==0)
        assert(widgets.MiniGenerateSelectionSubtitlesBtn.Enabled)
    ''', before_start='enable_cache(); tracks[1]=track(0)')
    assert not cache.with_name("recent.ref").exists()


def test_manual_refresh_cancels_queued_recent_check(startup, tmp_path):
    _recent(tmp_path)
    startup('''
        assert(rows_at_show==14 and not is_subtitle_loaded and read_names==0)
        search("late")
        tracks[1]=track(3)
        mini_win.On.MiniRefreshBtn.Clicked({})
        disp.On.Timeout({who=timer.ID})
        finish()
        assert(read_names==3 and #current_rows==3 and is_subtitle_loaded)
        assert(visible_count()==0 and not SEARCH_VIEW.resolve_source_ids)
    ''', before_start='enable_cache()')


def test_sleeping_host_can_retry_while_recent_search_stays_interactive(startup, tmp_path):
    _recent(tmp_path)
    startup('''
        assert(attempts==0 and rows_at_show==14)
        for i=1,4 do
            tick()
            assert(attempts==i and timer.Interval==160 and read_names==0)
            search(i%2==0 and "late" or "字幕")
            assert(#tree.items==(i%2==0 and 1 or 30))
            assert(SEARCH_VIEW.startup.snapshot and not prepare_mutation_snapshot("test"))
        end
        tick()
        assert(attempts==5 and timer.Interval==0 and #tree.items==1)
        assert(SEARCH_VIEW.startup.text_ready and not SEARCH_VIEW.startup.snapshot)
        finish()
        assert(is_subtitle_loaded and visible_count()==1 and read_names==128)
    ''', before_start='''
        enable_cache()
        attempts=0
        resolve.GetProjectManager=function(self)
            attempts=attempts+1
            if attempts==1 then error("waking up") end
            if attempts>4 then return self end
        end
    ''')


@pytest.mark.parametrize("action", ["timeout", "close", "track"])
def test_sleeping_host_can_stop_without_promoting_cached_rows(startup, tmp_path, action):
    _recent(tmp_path)
    startup(f'action="{action}"\n' + '''
        tick()
        search("late")
        assert(#tree.items==1 and timer.pending)
        if action=="close" then
            kill_normalize_background_process=function() end
            mini_win.On[WINDOW_META.mini_window_id].Close({})
        elseif action=="track" then
            resolve.GetCurrentProject=function(self) return self end
            mini_win.On.MiniTrackSpinUp.Clicked({})
        else
            finish()
            assert(#tree.items==0 and widgets.MiniSubtitlePlaceholderLabel.Text:find("没有打开的项目"))
        end
        disp.On.Timeout({who=timer.ID})
        assert(not timer.pending and not SEARCH_VIEW.startup)
        if action=="track" then
            assert(#current_rows==3 and is_subtitle_loaded and read_names==3)
        else
            assert(#current_rows==0 and not is_subtitle_loaded and read_names==0)
        end
    ''', before_start='enable_cache(); resolve.GetCurrentProject=function() return nil end')


def test_recent_range_only_exposes_saved_selection_and_rechecks_it(startup, tmp_path):
    full = _snapshot(tmp_path, "source")
    cache = full.with_name(full.name.replace("full", "range"))
    cache.write_text("SubFixSubs1\t128\t24\t0\tselection\t400\t850\n" + "".join(
        f"{i} {i*10} {i*10+8} {len(f'字幕{i}'.encode())}\n字幕{i}\n" for i in range(40, 85)
    ))
    cache.with_name("recent.ref").write_text(cache.name)
    startup('''
        assert(rows_at_show==14 and subtitle_data_map[tree.items[1]].start_frame==400)
        search("late")
        assert(#tree.items==0)
        search("字幕84")
        assert(#tree.items==1 and read_names==0)
        tick()
        assert(SEARCH_VIEW.startup.text_ready and not SEARCH_VIEW.startup.snapshot)
        finish()
        assert(#current_rows==45 and visible_count()==1 and read_names==45)
    ''', before_start='enable_cache(); marks={video={["in"]=400,["out"]=850}}')
