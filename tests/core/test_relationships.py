from datetime import UTC, datetime, timedelta

from notesmcp.core.relationships import (
    Graph,
    Node,
    build_tree,
    children_of,
    downstream,
    find_dependency_cycles,
    find_parent_cycles,
    longest_waiting_chain,
    open_blockers,
    progress,
    roots,
    upstream,
    would_create_parent_cycle,
)

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)


def _graph(nodes: list[Node], blocks: list[tuple[str, str]] | None = None) -> Graph:
    return Graph.build(nodes, blocks or [])


def test_roots_and_children_follow_parent_links() -> None:
    g = _graph([Node("e"), Node("a", parent_id="e"), Node("b", parent_id="e"), Node("x")])
    assert [n.id for n in roots(g)] == ["e", "x"]
    assert [n.id for n in children_of(g, "e")] == ["a", "b"]


def test_unknown_parent_is_treated_as_root() -> None:
    g = _graph([Node("a", parent_id="missing")])
    assert [n.id for n in roots(g)] == ["a"]


def test_progress_rolls_up_all_descendants_and_skips_placeholders() -> None:
    late = NOW - timedelta(days=1)
    g = _graph(
        [
            Node("e"),
            Node("a", parent_id="e", done=True),
            Node("b", parent_id="e", due_at=late),
            Node("c", parent_id="b"),
            Node("ghost", parent_id="e", is_placeholder=True),
        ]
    )
    p = progress(g, "e", now=NOW)
    assert (p.done, p.total, p.overdue) == (1, 3, 1)


def test_build_tree_nests_children_with_progress() -> None:
    g = _graph([Node("e"), Node("a", parent_id="e", done=True), Node("b", parent_id="a")])
    tree = build_tree(g, "e", now=NOW)
    assert [c.node.id for c in tree.children] == ["a"]
    assert [c.node.id for c in tree.children[0].children] == ["b"]
    assert tree.progress.total == 2


def test_build_tree_survives_parent_cycle() -> None:
    g = _graph([Node("a", parent_id="b"), Node("b", parent_id="a")])
    assert build_tree(g, "a", now=NOW).node.id == "a"
    assert find_parent_cycles(g) == [["a", "b"]]


def test_would_create_parent_cycle() -> None:
    g = _graph([Node("a"), Node("b", parent_id="a"), Node("c", parent_id="b")])
    assert would_create_parent_cycle(g, "a", "c") is True
    assert would_create_parent_cycle(g, "a", "a") is True
    assert would_create_parent_cycle(g, "c", "a") is False


def test_open_blockers_excludes_done() -> None:
    g = _graph([Node("a", done=True), Node("b"), Node("t")], [("a", "t"), ("b", "t")])
    assert [n.id for n in open_blockers(g, "t")] == ["b"]


def test_upstream_and_downstream_are_transitive() -> None:
    g = _graph([Node("a"), Node("b"), Node("c")], [("a", "b"), ("b", "c")])
    assert [n.id for n in upstream(g, "c")] == ["b", "a"]
    assert [n.id for n in downstream(g, "a")] == ["b", "c"]


def test_longest_waiting_chain_picks_longest_open_path() -> None:
    g = _graph(
        [Node("a"), Node("b"), Node("c"), Node("x"), Node("y", done=True)],
        [("a", "b"), ("b", "c"), ("x", "c"), ("y", "a")],
    )
    assert [n.id for n in longest_waiting_chain(g)] == ["a", "b", "c"]


def test_longest_waiting_chain_empty_without_edges() -> None:
    assert longest_waiting_chain(_graph([Node("a")])) == []


def test_dependency_cycle_is_reported_and_chain_terminates() -> None:
    g = _graph([Node("a"), Node("b"), Node("c")], [("a", "b"), ("b", "c"), ("c", "a")])
    assert find_dependency_cycles(g) == [["a", "b", "c"]]
    assert len(longest_waiting_chain(g)) <= 3
    assert {n.id for n in upstream(g, "a")} == {"b", "c"}


def test_edges_to_unknown_items_are_dropped() -> None:
    g = _graph([Node("a")], [("a", "ghost")])
    assert g.blocks == frozenset()
