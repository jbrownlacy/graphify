#!/usr/bin/env python
"""Temporary script to append render_scope_page function to html.py"""

code = '''

def render_scope_page(
    scope_slug: str,
    scope_graph: nx.Graph,
    scope_card: dict,
    communities: dict[int, list[str]],
    output_path: str,
    community_labels: dict[int, str] | None = None,
) -> None:
    """Render a scope's graph page with its cross-scope coupling panel.

    Generates scopes/<slug>/graph.html showing node-level detail plus a panel
    listing peer modules sourced from card.json's cross_scope field.

    Traces PRD stories 21 (coupling panel with counts), 22 (panel entries link to
    peer scope pages), and 23 (out-of-scope call targets produce no stub nodes).

    Args:
        scope_slug: Filesystem-safe scope identifier
        scope_graph: The scope's NetworkX graph (with qualified node IDs)
        scope_card: The scope's card dict (from build_card) with cross_scope field
        communities: Community assignments {cid: [node_id, ...]}
        output_path: Absolute path to scopes/<slug>/graph.html to write
        community_labels: Optional community labels {cid: "Label"}

    The function generates:
    - Node-level graph visualization (not community aggregates) for scopes under MAX_NODES_FOR_VIZ
    - Cross-scope coupling panel showing peer scopes with in/out edge counts
    - Each coupling panel entry links to ../../scopes/<peer_slug>/graph.html
    - Panel states "No cross-scope coupling" when cross_scope is empty
    - No stub nodes for out-of-scope targets (they're filtered out during build)
    """
    from pathlib import Path as _Path

    # Build cross-scope coupling panel HTML
    cross_scope = scope_card.get("cross_scope", {})
    coupling_html = ""

    if cross_scope:
        # Sort peers by total coupling (in + out) descending
        peers_sorted = sorted(
            cross_scope.items(),
            key=lambda p: p[1].get("in", 0) + p[1].get("out", 0),
            reverse=True
        )

        for peer_slug, counts in peers_sorted:
            in_count = counts.get("in", 0)
            out_count = counts.get("out", 0)
            peer_label = _html.escape(counts.get("label", peer_slug))

            coupling_html += f"""
        <div class="coupling-item">
          <a href="../../scopes/{_html.escape(peer_slug)}/graph.html">{peer_label}</a>
          <div class="coupling-counts">
            <span class="count-out" title="References from this scope to {peer_label}">{out_count} out</span>
            <span class="count-in" title="References from {peer_label} to this scope">{in_count} in</span>
          </div>
        </div>"""
    else:
        coupling_html = """
        <p class="coupling-empty">No cross-scope coupling</p>"""

    # Use the existing to_html function to render the graph visualization
    # This ensures we get the standard vis.js graph with all the features
    # We'll render to a temporary location and extract/modify the HTML content
    import tempfile
    temp_dir = _Path(tempfile.mkdtemp())
    temp_html = temp_dir / "temp_graph.html"

    try:
        # Render the graph using the existing to_html function
        to_html(
            scope_graph,
            communities,
            str(temp_html),
            community_labels=community_labels,
            node_limit=_viz_node_limit(),
        )

        # Read the generated HTML
        temp_content = temp_html.read_text(encoding="utf-8")

        # Build the coupling panel HTML
        coupling_panel_html = f"""
    <div id="coupling-panel">
      <h3>Cross-Scope Coupling</h3>
      <div id="coupling-list">
        {coupling_html}
      </div>
    </div>"""

        # Inject coupling panel between info-panel and legend-wrap
        if '<div id="legend-wrap">' in temp_content:
            modified_content = temp_content.replace(
                '<div id="legend-wrap">',
                coupling_panel_html + '\\n  <div id="legend-wrap">'
            )
        else:
            # Fallback: use the original content unchanged
            modified_content = temp_content

        # Add CSS for coupling panel
        coupling_styles = """
  #coupling-panel { padding: 14px; border-bottom: 1px solid #2a2a4e; max-height: 200px; overflow-y: auto; }
  #coupling-panel h3 { font-size: 13px; color: #aaa; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.05em; }
  #coupling-list { display: flex; flex-direction: column; gap: 6px; }
  .coupling-item { display: flex; justify-content: space-between; align-items: center; padding: 6px 8px; border-radius: 4px; background: #0f0f1a; border: 1px solid #2a2a4e; }
  .coupling-item:hover { border-color: #4E79A7; background: #1a1a2e; }
  .coupling-item a { color: #4E79A7; text-decoration: none; font-size: 12px; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .coupling-item a:hover { color: #6E9AC7; text-decoration: underline; }
  .coupling-counts { display: flex; gap: 8px; font-size: 11px; }
  .count-out { color: #f59e0b; }
  .count-in { color: #22c55e; }
  .coupling-empty { color: #555; font-style: italic; font-size: 12px; margin: 0; }
"""

        # Inject coupling styles into the <style> section
        if '</style>' in modified_content:
            modified_content = modified_content.replace(
                '</style>',
                coupling_styles + '\\n</style>'
            )

        # Write the final HTML
        _Path(output_path).write_text(modified_content, encoding="utf-8")  # nosec

    finally:
        # Clean up temp directory
        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)
'''

with open('graphify/exporters/html.py', 'a', encoding='utf-8') as f:
    f.write(code)

print("Function appended successfully!")
