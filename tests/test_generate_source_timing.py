"""Exercise source/timecode conversion in Resolve's Lua runtime."""

import json
import os
from pathlib import Path

import pytest

from test_normalize_length_options import run_lua  # noqa: F401


SOURCE_PATH = Path(os.environ.get("SUBFIX_TEST_GENERATE_CORE", str(
    Path(__file__).resolve().parents[1] / ".subfix_support/subfix_generate_selection_core.lua"
)))
SOURCE = SOURCE_PATH.read_text()
TIMING = SOURCE[SOURCE.index("local function get_audio_item_source_offset_frames("):
                SOURCE.index("local function build_audio_track_options_for_dialog(")]
SCOPES = SOURCE[SOURCE.index("local function timecode_to_frame("):
                SOURCE.index("local function get_audio_item_source_offset_frames(")]


@pytest.mark.parametrize("marks,source,start,end", [
    ("{audio={}, video={}}", "full_timeline", 1000, 3000),
    ("nil", "full_timeline", 1000, 3000),
    ("{audio={['in']=10, out=100}}", "in_out", 1010, 1100),
    ("{video={['in']=10}}", "in_out", 1010, 3000),
    ("{video={out=100}}", "in_out", 1000, 1100),
])
def test_generation_scope_and_audio_coverage(run_lua, marks, source, start, end):
    run_lua(HARNESS + SCOPES + TIMING + f"""
        source_fps=25; timeline_fps=25; source_frame=0
        timeline.GetStartFrame = function() return 1000 end
        timeline.GetEndFrame = function() return 3000 end
        timeline.GetMarkInOut = function() return {marks} end
        timeline.GetTrackCount = function() return 2 end
        local later = setmetatable({{GetStart=function() return 2800 end,
            GetEnd=function() return 3000 end}}, {{__index=item}})
        timeline.GetItemListInTrack = function(_, _, track)
            return track == 1 and {{item}} or {{later}}
        end
        local scope = assert(read_generation_scope(timeline, 25))
        assert(scope.source == '{source}' and scope.timeline_start_frame == 1000)
        assert(scope.start_frame == {start} and scope.end_frame == {end})
        local sources = assert(collect_audio_sources_for_scope(timeline, scope, 25))
        assert(sources[1].start_frame == {start})
        assert(sources[1].end_frame == math.min(1250, {end}))
        if {end} == 3000 then
            assert(#sources == 2 and sources[2].start_frame == 2800 and sources[2].end_frame == 3000)
        else
            assert(#sources == 1)
        end
    """)


@pytest.mark.parametrize("marks,last", [
    ("error('unavailable')", 3000),
    ("return {video={['in']=100, out=10}}", 3000),
    ("return {}", 1000),
])
def test_unreadable_or_invalid_scope_stops_generation(run_lua, marks, last):
    run_lua(SCOPES + f"""
        local scope, err = read_generation_scope({{
            GetStartFrame=function() return 1000 end,
            GetEndFrame=function() return {last} end,
            GetMarkInOut=function() {marks} end,
        }}, 25)
        assert(scope == nil and err)
    """)


@pytest.mark.parametrize("source_fps,timeline_fps,source_frame", [
    (59.94, 29.97, 492),
    (59.94, 29.97, 1261),
    (59.94, 29.97, 2021),
    (25, 25, 250),
    (24, 30, 240),
])
@pytest.mark.parametrize("linked", [False, True])
def test_source_audio_uses_source_fps_and_scope_uses_timeline_fps(
    run_lua, source_fps, timeline_fps, source_frame, linked
):
    run_lua(f"source_fps={source_fps}; timeline_fps={timeline_fps}; source_frame={source_frame}; linked={str(linked).lower()}")
    run_lua(HARNESS + TIMING + """
        -- Select seconds 2..5 within this timeline clip, not the full clip.
        local sources = assert(collect_audio_sources_for_scope(timeline,
            {mode='selection', start_frame=1000+2*timeline_fps, end_frame=1000+5*timeline_fps}, timeline_fps))
        assert(#sources == 1)
        local expected = source_frame/source_fps + 2 + (linked and 0.5 or 0)
        assert(math.abs(sources[1].source_start_seconds-expected)<0.000001,
            'wrong audio start: '..sources[1].source_start_seconds..' expected '..expected)
        assert(math.abs(sources[1].source_end_seconds-expected-3)<0.000001, 'wrong selected duration')
        assert(sources[1].file_path == (linked and '/linked.wav' or '/source.mov'))
        assert(sources[1].audio_channel_index == (linked and 1 or nil))
    """)


@pytest.mark.parametrize("failure", ["source_api", "fps_api", "missing_fps", "zero_fps", "negative_fps"])
def test_legacy_offset_keeps_timeline_frame_units(run_lua, failure):
    run_lua("source_fps=59.94; timeline_fps=29.97; source_frame=492; linked=false")
    run_lua(HARNESS + "failure=" + json.dumps(failure) + """
        if failure == 'source_api' then item.GetSourceStartFrame = nil
        else
            media.GetClipProperty = function(_, key)
                if key == 'File Path' then return '/source.mov' end
                if failure == 'fps_api' then error('unavailable') end
                if failure == 'zero_fps' then return 0 end
                if failure == 'negative_fps' then return -1 end
                return ''
            end
        end
    """ + TIMING + """
        local sources = assert(collect_audio_sources_for_scope(timeline,
            {mode='selection', start_frame=1000, end_frame=1000+3*timeline_fps}, timeline_fps))
        assert(math.abs(sources[1].source_start_seconds-246/timeline_fps)<0.000001,
            'fallback mixed source frames with timeline fps')
    """)


def test_complete_module_compiles(run_lua):
    run_lua("assert(loadfile(" + json.dumps(str(SOURCE_PATH)) + "))")


HARNESS = """
    WORK_SCOPE_MODE_SELECTION = 'selection'
    file_exists = function() return true end
    basename = function(path) return path end
    get_audio_track_display_name = function() return 'A1' end
    decode_json_text = function()
        return {embedded_audio_channels=2, track_mapping={['1']={channel_idx={3}}},
            linked_audio=linked and {['1']={path='/linked.wav',channels=2,offset=24000}} or {}}
    end
    media = {GetClipProperty=function(_, key)
        if key == 'FPS' then return source_fps end
        if key == 'Sample Rate' then return 48000 end
        if key == 'File Path' then return '/source.mov' end
    end}
    item = {
        GetStart=function() return 1000 end,
        GetEnd=function() return 1000+10*timeline_fps end,
        GetSourceStartFrame=function() return source_frame end,
        GetLeftOffset=function() return 246 end,
        GetMediaPoolItem=function() return media end,
        GetSourceAudioChannelMapping=function() return 'mapping' end,
        GetProperty=function() return false end,
    }
    timeline = {GetTrackCount=function() return 1 end,
        GetItemListInTrack=function() return {item} end}
"""


def test_track_names_are_selectable_before_clip_enumeration_or_file_access(run_lua):
    run_lua(HARNESS + TIMING + """
        local names, lists, opened, published = 0, 0, 0, false
        trim_text = function(s) return s end
        timeline.GetTrackCount = function() return 3 end
        timeline.GetTrackName = function(_, _, i) names = names + 1; return 'Mic' .. i end
        timeline.GetItemListInTrack = function(_, _, i)
            assert(published); lists = lists + 1
            return i == 1 and {} or {item}
        end
        file_exists = function() assert(published); opened = opened + 1; return false end
        local scope = {mode='selection', source='full_timeline', start_frame=1000, end_frame=1250,
            on_track_names = function(options)
                assert(names == 3 and lists == 0 and opened == 0 and #options == 3)
                assert(options[2].display_label == 'A2 Mic2' and not options[2].track_sources)
                published = true
            end}
        local found, err = collect_audio_sources_for_scope(timeline, scope, 25)
        assert(not found and err and published and names == 3 and lists == 3 and opened == 1)
    """)


def test_reused_media_is_checked_once_per_scan_and_rechecked_on_reopen(run_lua):
    run_lua(HARNESS + TIMING + """
        timeline_fps = 25; source_fps = 25; source_frame = 0
        local checks, media_reads, timing_reads = {}, 0, 0
        local online = false
        file_exists = function(path)
            checks[path] = (checks[path] or 0) + 1
            return online
        end
        item.GetMediaPoolItem = function() media_reads = media_reads + 1; return media end
        item.GetStart = function() timing_reads = timing_reads + 1; return 1000 end
        timeline.GetItemListInTrack = function() return {item, item, item} end
        local scope = {mode='selection', source='full_timeline', start_frame=1000, end_frame=1250}
        assert(not collect_audio_sources_for_scope(timeline, scope, 25))
        assert(checks['/source.mov'] == 1 and media_reads == 3 and timing_reads == 0)
        linked = true; online = true
        local sources = assert(collect_audio_sources_for_scope(timeline, scope, 25))
        assert(#sources == 3 and media_reads == 6 and timing_reads == 3)
        assert(checks['/source.mov'] == 2 and checks['/linked.wav'] == 1)
        scope.source = 'in_out'; scope.start_frame = 1300; scope.end_frame = 1400
        assert(not collect_audio_sources_for_scope(timeline, scope, 25))
        assert(media_reads == 6, 'out-of-range clips should not read media')
    """)


def test_media_properties_are_shared_but_clip_offsets_and_channels_are_not(run_lua):
    run_lua(HARNESS + TIMING + """
        local calls = {}
        media.GetClipProperty = function(_, key)
            calls[key] = (calls[key] or 0) + 1
            return ({FPS = 50, ['Sample Rate'] = 48000, ['File Path'] = '/source.mov'})[key]
        end
        local function clip(frame, channel)
            return setmetatable({
                GetSourceStartFrame = function() return frame end,
                GetSourceAudioChannelMapping = function() return tostring(channel) end,
            }, {__index = item})
        end
        decode_json_text = function(channel)
            return {track_mapping = {{channel_idx = {tonumber(channel)}}},
                linked_audio = {{path='/linked.wav', channels=2, offset=24000}}}
        end
        timeline_fps = 25
        timeline.GetItemListInTrack = function() return {clip(50, 1), clip(100, 2)} end
        local scope = {mode='selection', start_frame=1000, end_frame=1250, group_by_track=true}
        local sources = assert(collect_audio_sources_for_scope(timeline, scope, 25))
        assert(calls['File Path'] == 1 and calls.FPS == 1 and calls['Sample Rate'] == 1)
        assert(sources[1].source_start_seconds == 1.5 and sources[1].audio_channel_index == 1)
        assert(sources[2].source_start_seconds == 2.5 and sources[2].audio_channel_index == 2)
        assert(collect_audio_sources_for_scope(timeline, scope, 25))
        assert(calls['File Path'] == 2 and calls.FPS == 2 and calls['Sample Rate'] == 2)
    """)


@pytest.fixture
def timeline_cache(run_lua, tmp_path):
    root = tmp_path / "Library/Caches/SubFix/AudioChecks"
    root.mkdir(parents=True)
    run_lua(HARNESS + "home = " + json.dumps(str(tmp_path)) + """
        timeline_fps = 25; source_fps = 25; source_frame = 0
        project_id, timeline_id, now = 'project-A', 'edit-1', 1000
        local project = {GetUniqueId=function() return project_id end}
        timeline.GetUniqueId = function() return timeline_id end
        local os = setmetatable({
            getenv = function() return home end, time = function() return now end
        }, {__index=os})
        local function trim_text(s) return s end
        local function shell_quote(s) return "'" .. s:gsub("'", "'\\\\''") .. "'" end
        local function write_text_file(path, text)
            if refuse_save then return false end
            local file = assert(io.open(path, 'wb')); file:write(text); file:close(); return true
        end
        mtime, probes, files, denied = 1, 0, {}, {}
        local bmd = {direxists=function() return true end, readdir=function(dir)
            probes = probes + 1
            if unavailable then error('directory status unavailable') end
            return {{IsDir=true, CreateTime=1, WriteTime=mtime}}
        end}
        file_exists = function(path)
            files[path] = (files[path] or 0) + 1
            if denied[path] then return false, denied[path] end
            return true
        end
        local function clip(path)
            local pool = {GetClipProperty=function(_, key)
                return key == 'File Path' and path or 25
            end}
            return setmetatable({GetMediaPoolItem=function() return pool end}, {__index=item})
        end
        function set_paths(...)
            local clips = {}
            for _, path in ipairs({...}) do clips[#clips+1]=clip(path) end
            timeline.GetItemListInTrack = function() return clips end
        end
        set_paths('/local/a', '/local/b')
    """ + SOURCE[SOURCE.index("local function resolve_object_id("):
                 SOURCE.index("local function write_generate_reference(")] + TIMING + """
        function scan(force, source, choose)
            local control = {force_refresh=force, request=choose and {tracks={[2]=true}}}
            local result = collect_audio_sources_for_scope(timeline, {
                mode='selection',source=source or 'full_timeline',project=project,control=control,
                on_selected=choose,
                start_frame=1000,end_frame=1250,group_by_track=true
            }, 25)
            hits = control.cache_hits or 0
            return result or {}
        end
    """)
    return run_lua, root


def test_timeline_cache_reuses_files_but_always_reads_current_cuts_and_paths(timeline_cache):
    run, root = timeline_cache
    run("""
        assert(#scan() == 2 and hits == 0 and probes == 1)
        source_frame = 50
        item.GetStart = function() return 1010 end
        local next_scan = scan()
        assert(hits == 2 and probes == 2 and files['/local/a'] == 1)
        assert(next_scan[1].start_frame == 1010 and next_scan[1].source_start_seconds == 2)
        set_paths('/local/b', '/local/relinked')
        local changed = scan()
        assert(hits == 1 and changed[2].file_path == '/local/relinked')
        assert(files['/local/b'] == 1 and files['/local/relinked'] == 1)
        mtime = 2; denied['/local/b'] = 2
        assert(#scan() == 1 and hits == 0)
        denied['/local/b'] = nil
        assert(#scan() == 2 and hits == 1)
    """)
    assert len(list(root.iterdir())) == 1
    assert next(root.iterdir()).stat().st_mode & 0o077 == 0


def test_timeline_cache_scopes_ids_has_no_expiry_and_can_be_forced(timeline_cache):
    run, _ = timeline_cache
    run("""
        assert(#scan() == 2 and hits == 0)
        timeline_id = 'edit-2'; assert(#scan() == 2 and hits == 0)
        timeline_id = 'edit-1'; project_id = 'project-a'; assert(#scan() == 2 and hits == 0)
        project_id = 'project-A'
        local before = files['/local/a']
        for _, t in ipairs({1299, 1300, 1301, 1000 + 365 * 86400, 900}) do
            now = t
            assert(#scan() == 2 and hits == 2 and files['/local/a'] == before)
        end
        assert(#scan(true) == 2 and hits == 0)
        assert(files['/local/a'] == before + 1)
        timeline_id = nil; assert(#scan() == 2 and hits == 0)
    """)


def test_partial_scan_retains_other_files_and_full_scan_prunes_removed_paths(timeline_cache):
    run, root = timeline_cache
    run("assert(#scan() == 2 and hits == 0)")
    cache_file = next(root.iterdir())
    original = cache_file.read_bytes()
    run("""
        now = 1000000
        set_paths('/local/b')
        assert(#scan(false, 'in_out') == 1 and hits == 1)
    """)
    assert cache_file.read_bytes() == original
    run("""
        set_paths('/local/b', '/local/c')
        assert(#scan(false, 'in_out') == 2 and hits == 1)
        set_paths('/local/a', '/local/b', '/local/c')
        assert(#scan() == 3 and hits == 3)
        set_paths('/local/a')
        assert(#scan() == 1 and hits == 1)
    """)
    assert b"/local/b" not in cache_file.read_bytes()
    run("""
        set_paths('/local/a', '/local/b')
        assert(#scan() == 2 and hits == 1)
    """)


def test_early_single_track_confirmation_saves_only_checked_paths(timeline_cache):
    run, _ = timeline_cache
    run("""
        assert(#scan() == 2)
        timeline.GetTrackCount = function() return 2 end
        local function select_second()
            set_paths('/local/c')
            scan(false, 'full_timeline', function(found) coroutine.yield(found) end)
        end
        local ok, selected = coroutine.resume(coroutine.create(select_second))
        assert(ok and #selected == 1 and selected[1].track_index == 2)
        timeline.GetTrackCount = function() return 1 end
        now = 1000000
        set_paths('/local/a', '/local/b', '/local/c')
        assert(#scan() == 3 and hits == 3)
    """)


def test_denied_volume_recovery_and_new_paths_are_not_hidden_by_cached_failures(timeline_cache):
    run, _ = timeline_cache
    run("""
        local vol = '/Volumes/shared'
        local a, b, c = vol..'/a', vol..'/b', vol..'/c'
        denied[vol], denied[a], denied[b] = 1, 1, 1
        set_paths(a, b, '/local/d')
        assert(#scan() == 1 and hits == 0)
        now = 1000000
        set_paths(a, b, c)
        assert(#scan() == 1 and hits == 2 and files[a] == 1 and files[c] == 1)
        denied[vol], denied[a], denied[b] = nil, nil, nil
        assert(#scan() == 3 and hits == 1 and files[a] == 2)
    """)


def test_broken_cache_or_unavailable_storage_does_not_block_scan(timeline_cache):
    run, root = timeline_cache
    run("assert(#scan() == 2)")
    next(root.iterdir()).write_bytes(b"truncated")
    run("""
        assert(#scan() == 2 and hits == 0)
        unavailable = true
        assert(#scan() == 2 and hits == 0)
        unavailable, refuse_save = false, true
        assert(#scan() == 2 and hits == 0)
        assert(#scan() == 2 and hits == 0)
    """)


def test_discovery_skips_invalid_clips_and_keeps_muted_track_labels_and_order(run_lua):
    options = SOURCE[SOURCE.index("local function build_audio_track_options_for_dialog("):
                     SOURCE.index("function range_intersects_selection(")]
    run_lua(HARNESS + TIMING + options + """
        timeline_fps = 25; source_fps = 25; source_frame = 0
        local reads = 0
        local function clip(first, muted)
            return setmetatable({
                GetStart = function() reads = reads + 1; return first end,
                GetSourceAudioChannelMapping = function() return muted and 'muted' or 'audio' end
            }, {__index = item})
        end
        decode_json_text = function(value) return {track_mapping={{mute=value=='muted'}}} end
        local tracks = {
            {clip(1100, true), clip(1050, false), clip(1000, false)},
            {clip(1300, false)},
            {clip(1010, true), clip(1000, true)},
            {clip(1000, false), clip(1020, false)},
        }
        timeline.GetTrackCount = function() return #tracks end
        timeline.GetItemListInTrack = function(_, _, i) return tracks[i] end
        local preview
        local scope = {mode='selection', start_frame=1000, end_frame=1250, group_by_track=true,
            on_tracks = function(found)
                assert(reads == 6 and not preview)
                preview = build_audio_track_options_for_dialog(found, true)
                assert(#preview == 3 and preview[1].display_label == 'A1')
                assert(preview[2].display_label == 'A3（静音）' and preview[3].display_label == 'A4')
                assert(not preview[1].track_sources and not found[2].track_sources)
            end}
        local sources = assert(collect_audio_sources_for_scope(timeline, scope, 25))
        local result = build_audio_track_options_for_dialog(sources)
        assert(reads == 8 and #sources == 7 and #result == 3)
        for i, track in ipairs(result) do
            assert(track.display_label == preview[i].display_label and #track.track_sources == 2)
        end
        assert(result[1].track_sources[1].item_index == 3 and result[1].track_sources[2].item_index == 2)
    """)


@pytest.mark.parametrize("phase", ["names", "mid_clip", "after_discovery", "first"])
def test_priority_scan_delivers_complete_requested_tracks_and_can_resume(run_lua, phase):
    run_lua("phase = " + json.dumps(phase) + HARNESS + TIMING + """
        timeline_fps = 25; source_fps = 25; source_frame = 0
        local control, reads, calls = {}, {}, {}
        local function choose()
            control.request = phase == 'first' and {first=true} or {tracks={[3]=true}}
        end
        local function clip(track, index)
            return setmetatable({GetStart = function()
                local key = track * 10 + index
                assert(not reads[key], 'read the same clip twice')
                reads[key] = true
                return 1000 + index
            end}, {__index=item})
        end
        timeline.GetTrackCount = function() return 4 end
        timeline.GetItemListInTrack = function(_, _, track)
            assert(not calls[track]); calls[track] = true
            if track == 1 and phase == 'first' then return {} end
            return {clip(track, 1), clip(track, 2), clip(track, 3)}
        end
        local priority_done = false
        local scope = {mode='selection', start_frame=1000, end_frame=1250, group_by_track=true,
            control=control, on_track_names=function()
                if phase == 'names' or phase == 'first' then choose() end
            end,
            on_progress=function()
                if phase == 'mid_clip' and reads[11] and not priority_done then choose() end
            end,
            on_selected=function(found)
                assert(not priority_done and #found == 3)
                for i,source in ipairs(found) do
                    assert(source.track_index == (phase == 'first' and 2 or 3) and source.item_index == i)
                end
                if phase == 'names' then assert(not calls[1] and not calls[2] and not calls[4]) end
                if phase == 'first' then assert(not calls[3] and not calls[4]) end
                if phase == 'mid_clip' then assert(reads[11] and not reads[12] and not calls[2]) end
                if phase == 'after_discovery' then assert(reads[11] and reads[41] and not reads[12]) end
                priority_done = true
                control.request = nil
            end}
        if phase ~= 'mid_clip' then
            scope.on_tracks = function() if phase == 'after_discovery' then choose() end end
        end
        local result = assert(collect_audio_sources_for_scope(timeline, scope, 25))
        assert(priority_done and #result == (phase == 'first' and 9 or 12))
    """)


def test_late_range_queries_end_first_without_assuming_sorted_clips(run_lua):
    run_lua(HARNESS + TIMING + """
        timeline_fps = 25; source_fps = 25; source_frame = 0
        local starts = 0
        local function clip(first, last)
            return setmetatable({
                GetStart = function() starts = starts + 1; return first end,
                GetEnd = function() return last end
            }, {__index=item})
        end
        timeline.GetItemListInTrack = function()
            return {clip(1000,1200), clip(1900,2000), clip(1200,1800), clip(1750,1860)}
        end
        local found = assert(collect_audio_sources_for_scope(timeline,
            {mode='selection', source='in_out', start_frame=1800, end_frame=1900,
             timeline_start_frame=1000,timeline_end_frame=2000}, 25))
        assert(starts == 2 and #found == 1 and found[1].item_index == 4)
        assert(found[1].start_frame == 1800 and found[1].end_frame == 1860)
    """)


def test_shared_method_requires_distinct_receivers(run_lua):
    run_lua(HARNESS + TIMING + """
        local first = {id='a', GetUniqueId=function() return 'a' end, GetStart=function(self) return self.id end}
        local second = {id='b', GetUniqueId=function() return 'b' end}
        assert(not audio_clip_readers(first, second).start)
        first.GetUniqueId = function(self) return self.id end
        assert(audio_clip_readers(first, second).start(second) == 'b')
        second.GetUniqueId = nil
        assert(not audio_clip_readers(first, second).start)
    """)


@pytest.mark.parametrize("binding", ["shared", "bound", "throws", "empty"])
def test_media_path_reader_validates_receivers_and_falls_back(run_lua, binding):
    run_lua("binding = " + json.dumps(binding) + HARNESS + TIMING + """
        local readers = {media = item.GetMediaPoolItem}
        local function pool(path)
            local m = {path=path}
            function m.GetClipProperty(self, key)
                assert(key == 'File Path')
                if binding == 'bound' then return path end
                if self ~= m and self.path == 'c' then
                    if binding == 'throws' then error('incompatible receiver') end
                    if binding == 'empty' then return '' end
                end
                return self.path
            end
            return m
        end
        assert(audio_media_path(pool('a'), readers) == 'a')
        assert(audio_media_path(pool('a'), readers) == 'a' and not readers.path_reader)
        assert(audio_media_path(pool('b'), readers) == 'b')
        assert((readers.path_reader ~= nil) == (binding ~= 'bound'))
        assert(audio_media_path(pool('c'), readers) == 'c')
        assert((readers.path_reader ~= nil) == (binding == 'shared'))
        assert(audio_media_path(pool('d'), readers) == 'd')
    """)


@pytest.mark.parametrize("interrupt", ["properties", "files", "preview"])
def test_full_track_resumes_partial_batch_without_repeating_or_skipping_clips(run_lua, interrupt):
    run_lua("interrupt = " + json.dumps(interrupt) + HARNESS + TIMING + """
        timeline_fps = 25; source_fps = 25; source_frame = 0
        local control, reads, paths, tracks = {}, {}, {}, {{}, {}}
        local resumed, preview = false, false
        local function clip(id)
            local pool = {GetClipProperty=function(_, key)
                return key == 'File Path' and '/Volumes/shared/' .. id or 25
            end}
            return setmetatable({GetMediaPoolItem=function()
                assert(not reads[id], 'duplicate clip read')
                reads[id] = true
                if id == 70 then return nil end
                return pool
            end}, {__index=item})
        end
        for i = 1, 143 do tracks[1][i] = clip(i) end
        tracks[2] = {clip(201), clip(202)}
        timeline.GetTrackCount = function() return #tracks end
        timeline.GetItemListInTrack = function(_, _, i) return tracks[i] end
        file_exists = function(path)
            local id = tonumber(path:match('(%d+)$'))
            assert(not paths[id], 'duplicate file check')
            paths[id] = true
            return id > 80
        end
        local scope = {mode='selection', source='full_timeline', start_frame=1000,
            end_frame=1250, group_by_track=true, control=control,
            on_tracks=function() preview = true end,
            on_progress=function(track)
                if resumed or control.request then return end
                if (interrupt == 'properties' and reads[12]) or
                   (interrupt == 'files' and paths[12]) or
                   (interrupt == 'preview' and preview) then
                    control.request = {tracks={[2]=true}}
                end
            end,
            on_selected=function(selected)
                assert(#selected == 2 and selected[1].track_index == 2)
                if interrupt == 'properties' then assert(not reads[13] and not paths[12]) end
                if interrupt == 'files' then assert(not paths[13]) end
                if interrupt == 'preview' then assert(paths[81] and not paths[82]) end
                control.request = nil
                resumed = true
            end}
        local result = assert(collect_audio_sources_for_scope(timeline, scope, 25))
        assert(resumed and #result == 65)
        local next_index = 81
        for _, source in ipairs(result) do
            if source.track_index == 1 then
                assert(source.item_index == next_index)
                next_index = next_index + 1
            end
        end
        assert(next_index == 144 and not paths[70] and paths[143])
    """)


@pytest.mark.parametrize("start,end,expected_start", [
    (1000, 1250, 1050), (1025, 1049, None), (1100, 1225, 1100),
])
def test_negative_linked_offset_preserves_recorder_start_on_timeline(run_lua, start, end, expected_start):
    run_lua(HARNESS + TIMING + f"""
        source_fps=25; timeline_fps=25; source_frame=50
        decode_json_text=function() return {{embedded_audio_channels=2,
            track_mapping={{['1']={{channel_idx={{3}}}}}},
            linked_audio={{['1']={{path='/linked.wav',channels=1,offset=-192000}}}}
        }} end
        local sources = collect_audio_sources_for_scope(timeline,
            {{mode='selection',start_frame={start},end_frame={end}}}, 25)
    """ + ("""
        assert(not sources, 'scope ended before the recorder started')
    """ if expected_start is None else f"""
        local clip = assert(sources)[1]
        assert(clip.start_frame == {expected_start} and clip.end_frame == {end})
        assert(clip.source_start_seconds == ({expected_start}-1050)/25)
        assert(clip.source_end_seconds == ({end}-1050)/25)
    """))
