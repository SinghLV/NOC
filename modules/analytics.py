"""Screen module for Analytics Studio: preset charts and a chart switcher over SQL datasets."""
import streamlit as st
from modules import charts, data_access as db
from modules.ui_common import q, chart_switcher

GALLERY_SIZE = 6


def render():
    st.subheader("Analytics Studio")
    st.caption("Every chart is drawn from a SQL query on the live database; open 'SQL' under a chart to see it.")
    gallery, switcher = st.tabs(["Preset charts", "Chart switcher"])

    with gallery:
        presets = db.ANALYTICS_PRESETS[:GALLERY_SIZE]
        for start in range(0, len(presets), 2):
            for col, preset in zip(st.columns(2), presets[start:start + 2]):
                with col:
                    st.markdown(f"**{preset.name}** · {preset.chart.lower()}")
                    st.caption(preset.description)
                    try:
                        fig = charts.make_chart(q(preset.sql), preset.chart, preset.x, preset.y, preset.color)
                        fig.update_layout(height=320)
                        st.plotly_chart(fig, use_container_width=True, key=f"gallery_{start}_{preset.name}")
                    except ValueError as exc:
                        st.info(str(exc))
                    with st.expander("SQL"):
                        st.code(preset.sql, language="sql")

    with switcher:
        names = [p.name for p in db.ANALYTICS_PRESETS]
        preset = db.ANALYTICS_PRESETS[names.index(st.selectbox("Dataset", names, key="studio_dataset"))]
        st.caption(preset.description)
        with st.expander("SQL behind this dataset"):
            st.code(preset.sql, language="sql")
        df = q(preset.sql)
        st.caption(f"Switch between {len(charts.CHART_TYPES)} chart types; types that do not fit the columns say why.")
        chart_switcher(df, "studio", preset)
        with st.expander(f"Data ({len(df)} rows)"):
            st.dataframe(df, use_container_width=True, hide_index=True)
