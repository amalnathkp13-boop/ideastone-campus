def migrate(cr, _version):
    """Keep view IDs stable while giving their XML records new external IDs."""
    cr.execute("""
        UPDATE ir_model_data
           SET name = replace(name, 'vcet_', 'campus_')
         WHERE module = 'ideastone_campus'
           AND model = 'ir.ui.view'
           AND name IN ('vcet_browser_icon', 'vcet_backend_touch_icon', 'vcet_browser_tab')
    """)
