"""Cursor identity, lazy invalidation and removal of experimental backgrounds."""
import json
from collections import Counter
from unittest.mock import patch

from test_v11 import app_for, scanned, wait_for
from textual.widgets import DataTable, Static, TabbedContent

from dirlume import naming
from dirlume.settings import Settings
from dirlume.view3d import View3D


def row_key(app, selector):
    table = app.main.query_one(selector, DataTable)
    return table.ordered_rows[table.cursor_row].key.value


def assert_selected(app, sid):
    assert app.ws.strategy_id_of(app.ws.get()) == sid
    assert app.ws.last_strategy == sid
    assert row_key(app, '#strategies') == sid
    cmp = app.main.query_one('#compare', DataTable)
    if cmp.row_count:
        assert row_key(app, '#compare') == app.ws.selected


async def test_visual_strategy_cursor_survives_refresh_tabs_toggle_and_compare(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.proposals and app.view == 'proposal')
        app.refresh_all()
        await pilot.pause(.1)
        app.action_tab('tab-strategies')
        await pilot.pause(.1)
        table = app.main.query_one('#strategies', DataTable)
        # Move to NONFIRST rows, assert both model and real DataTable cursor after queues drain.
        for sid in ['flatten', 'chrono', 'type']:
            table.focus()
            index = next(i for i, s in enumerate(app.ws.strategies) if s.id == sid)
            table.move_cursor(row=index)
            await wait_for(pilot, lambda sid=sid: app.ws.last_strategy == sid)
            for _ in range(3):
                app.refresh_all()
                await pilot.pause(.08)
                assert_selected(app, sid)
            assert table.get_row(sid)[0] == '*'
            for tab in ['tab-3d', 'tab-graph', 'tab-details', 'tab-compare', 'tab-preview',
                        'tab-insights', 'tab-search', 'tab-log', 'tab-strategies']:
                app.action_tab(tab)
                await pilot.pause(.05)
                assert_selected(app, sid)
            # v while the table is focused must NOT turn itself back to proposal.
            app.action_toggle_view()
            await pilot.pause(.1)
            assert app.view == 'current'
            assert_selected(app, sid)
            app.action_toggle_view()
            await pilot.pause(.1)
            assert app.view == 'proposal'
            assert_selected(app, sid)
        app.action_tab('tab-compare')
        await pilot.pause(.1)
        cmp = app.main.query_one('#compare', DataTable)
        cmp.focus()
        index = next(i for i, p in enumerate(app.ws.proposals) if p.spec.method == 'para')
        cmp.move_cursor(row=index)
        await wait_for(pilot, lambda: app.ws.get().spec.method == 'para')
        app.action_tab('tab-strategies')
        await pilot.pause(.1)
        assert_selected(app, 'para')


async def test_cursor_identity_survives_regenerate_rescan_and_rank_reorder(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.proposals and app.view == 'proposal')
        app.refresh_all()
        await pilot.pause(.1)
        app.action_tab('tab-strategies')
        await pilot.pause(.1)
        app._use_strategy('chrono')
        await pilot.pause(.1)
        # Reorder ranks: stable strategy ID, not prior numeric row.
        app.ws.strategies.reverse()
        app.ws.touch()
        app.refresh_all()
        await pilot.pause(.1)
        assert_selected(app, 'chrono')
        old = app.ws.selected
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.selected != old)
        await pilot.pause(.1)
        assert_selected(app, 'chrono')
        old = app.ws.tree
        app.action_scan()
        await wait_for(pilot, lambda: app.ws.tree is not old and app.ws.proposals)
        await pilot.pause(.1)
        assert_selected(app, 'chrono')


async def test_highlight_missing_cluster_builds_it_and_preserves_existing_edits(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.proposals and app.view == 'proposal')
        app.refresh_all()
        await pilot.pause(.1)
        original = app.ws.proposals[0]
        fid = next(iter(original.targets))
        original.rename_file(fid, 'manual.txt')
        app.ws.touch()
        target = original.targets[fid]
        app.action_tab('tab-strategies')
        await pilot.pause(.1)
        table = app.main.query_one('#strategies', DataTable)
        table.focus()
        table.move_cursor(row=next(i for i, s in enumerate(app.ws.strategies) if s.id == '@date'))
        await wait_for(pilot, lambda: app.ws.last_strategy == '@date')
        await pilot.pause(.1)
        assert_selected(app, '@date')
        assert app.ws.get(original.id) is original
        assert original.targets[fid] == target


async def test_clean_tab_switches_do_not_rebuild_any_panes(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.proposals and app.view == 'proposal')
        app.refresh_all()
        await pilot.pause(.1)
        # Warm all lazy panes once.
        tabs = ['tab-3d', 'tab-graph', 'tab-details', 'tab-compare', 'tab-preview',
                'tab-strategies', 'tab-insights', 'tab-search', 'tab-log']
        for tab in tabs:
            app.action_tab(tab)
            await pilot.pause(.03)
        counts = Counter()
        names = ['fill_tree', 'fill_3d', 'fill_graph', 'fill_compare', 'fill_preview', 'fill_strategies', 'fill_insights', 'show_details']
        originals = {n: getattr(app, n) for n in names}
        for name in names:
            def wrapped(_name=name):
                counts[_name] += 1
                return originals[_name]()
            setattr(app, name, wrapped)
        for _ in range(2):
            for tab in tabs:
                app.action_tab(tab)
                await pilot.pause(.03)
        for _ in range(4):
            app.refresh_all()
        await pilot.pause(.1)
        assert not counts, counts
        # Selection changes need only tree + visible pane; not hidden Compare / dry run / Insights.
        app.action_tab('tab-strategies')
        await pilot.pause(.2)
        counts.clear()
        assert app._active_tab() == 'tab-strategies'
        app._use_strategy('flatten')
        await pilot.pause(.1)
        assert counts['fill_tree'] == 1
        assert counts['fill_strategies'] == 1
        assert counts['fill_compare'] == counts['fill_preview'] == counts['fill_insights'] == counts['fill_3d'] == 0


async def test_naming_scan_apply_undo_invalidate_cached_shapes_and_previews(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.proposals and app.view == 'proposal')
        app.refresh_all()
        await pilot.pause(.1)
        app._use_strategy('flatten')
        app.action_tab('tab-preview')
        await pilot.pause(.1)
        old_shape = app._children()
        old_preview = app.main.query_one('#preview', Static).render()
        app.ws.set_naming(naming.preset('sequence'), auto=False)
        app.refresh_all()
        await pilot.pause(.1)
        assert app._children() is not old_shape
        assert app.main.query_one('#preview', Static).render() != old_preview
        # Apply & undo (fixtures only) rescan and replace the underlying tree.
        tree = app.ws.tree
        app.ws.apply(None, 'in-place')
        app.refresh_all()
        await pilot.pause(.1)
        assert app.ws.tree is not tree
        assert app.current_prop() is None
        assert 'Generate proposals' in str(app.main.query_one('#preview', Static).render())
        assert all('/' not in f.rel for f in app.ws.tree.files)
        app.ws.undo()
        app.refresh_all()
        await pilot.pause(.1)
        assert any('/' in f.rel for f in app.ws.tree.files)
        app.ws.propose(preferred='flatten')
        app.refresh_all()
        app.action_tab('tab-strategies')
        await pilot.pause(.1)
        assert_selected(app, 'flatten')


async def test_shapes_reused_and_stats_not_recomputed_for_selection(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.proposals and app.view == 'proposal')
        app.refresh_all()
        await pilot.pause(.1)
        app.action_tab('tab-compare')
        await pilot.pause(.1)
        with patch.object(app.ws, 'children', wraps=app.ws.children) as children:
            assert app._children() is app._children()
            assert children.call_count == 0  # already populated by the tree
        old_data = app.ws.data_version
        app._use_strategy('chrono')
        assert app.ws.data_version == old_data
        # cached stats all exist from Compare, selecting should not recompute them
        p = app.ws.get()
        with patch.object(p, 'stats', wraps=p.stats) as stats:
            app.refresh_all()
            await pilot.pause(.1)
            assert stats.call_count == 0


async def test_legacy_transparency_true_cannot_affect_any_theme(small_tree, tmp_path):
    f = tmp_path / 's.json'
    f.write_text(json.dumps({'theme': 'nord', 'model_chosen': True, 'theme_migrated_200a3': True,
                             'view': {'transparent': True, 'strategies_after_scan': False}}))
    st = Settings(f)
    app = app_for(small_tree, settings=st)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        assert app.theme == 'nord'
        assert not app.has_class('transparent')
        assert not app.main.has_class('transparent')
        assert not hasattr(app.main.query_one(View3D), 'transparent')
        assert 'transparent' not in st.data['view']
        app.action_set_theme('gruvbox')
        await pilot.pause(.05)
        assert app.main.query_one(View3D).palette.id == 'gruvbox'
        assert app.main.query_one('#right', TabbedContent).active


async def test_search_results_invalidate_after_rescan_including_empty_query(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_tab('tab-search')
        await pilot.pause(.1)
        app._run_search('')
        table = app.main.query_one('#search-results', DataTable)
        count = table.row_count
        (small_tree / 'new-file.txt').write_text('synthetic new data')
        app.ws.scan()
        app.refresh_all()
        await pilot.pause(.1)
        assert table.row_count == count + 1


async def test_new_selection_supersedes_slow_missing_strategy(small_tree):
    import threading

    app = app_for(small_tree)
    entered, release = threading.Event(), threading.Event()
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_propose()
        await wait_for(pilot, lambda: app.ws.proposals and app.view == 'proposal')
        build = app.ws.proposal_for

        def slow(sid, label=None):
            entered.set()
            release.wait(3)
            return build(sid, label)

        with patch.object(app.ws, 'proposal_for', side_effect=slow):
            app._use_strategy('@date')
            await wait_for(pilot, entered.is_set)
            app._use_strategy('type')
            release.set()
            await pilot.pause(.3)
        assert app.ws.strategy_id_of(app.ws.get()) == 'type'
        assert app.ws.last_strategy == 'type'
        assert not any(p.origin == '@date' for p in app.ws.proposals)
        assert app._pending_strategy == ''
