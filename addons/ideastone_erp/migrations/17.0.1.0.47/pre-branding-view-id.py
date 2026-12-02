def migrate(cr, _version):
    cr.execute("""
        UPDATE ir_model_data
           SET name = 'campus_website_touch_icon'
         WHERE module = 'ideastone_erp'
           AND model = 'ir.ui.view'
           AND name = 'vcet_website_touch_icon'
    """)
