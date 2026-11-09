"""Diagnostic rendering of existing trace data; this does not render Plotly."""
import pytest

from norway import ui


def test_production_trace_png(dashboard, evidence_dir):
    pytest.importorskip('matplotlib')
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from pandas import to_datetime

    app, _ = dashboard
    bundle = app.session_state['review_bundle']
    expectation = bundle['production']['conditional_forecast']
    chart = ui.production_chart(bundle['production']['daily_comparison'], expectation,
                                bundle['production']['diagnostics']['forecast_mcm_d'])
    (evidence_dir / 'production-plotly.json').write_text(chart.to_json(), encoding='utf-8')
    figure = Figure(figsize=(10, 4), layout='constrained')
    canvas = FigureCanvasAgg(figure)
    axes = figure.subplots()
    styles = {None: '-', 'solid': '-', 'dash': '--', 'dot': ':'}
    for trace in chart.data:
        assert trace.type == 'scatter', 'Preview supports only this line-chart contract'
        axes.plot(to_datetime(list(trace.x)), [float('nan') if v is None else v for v in trace.y],
                  label=trace.name, color=trace.line.color, linestyle=styles[trace.line.dash],
                  marker='o' if 'markers' in trace.mode else None, markersize=3)
    axes.set(title='Synthetic fixture — dashboard trace data (Matplotlib preview)', ylabel='mcm/d')
    axes.legend(fontsize=8)
    axes.grid(alpha=.2)
    figure.autofmt_xdate()
    canvas.print_png(str(evidence_dir / 'production-traces.png'))
    assert (evidence_dir / 'production-traces.png').stat().st_size > 1000
