{
    "name": "Ideastone Campus Development",
    "summary": "Scheduling, academic progress, evaluation, careers, recovery and access governance",
    "version": "17.0.1.0.1",
    "license": "OPL-1",
    "depends": ["ideastone_campus_services", "project"],
    "auto_install": True,
    "data": ["security/groups.xml", "security/ir.model.access.csv", "security/rules.xml",
             "views/workspaces.xml", "views/portal.xml", "data/cron.xml"],
    "assets": {"web.assets_frontend": ["ideastone_campus_advanced/static/src/mobile.js",
        "ideastone_campus_advanced/static/src/portal.scss",
        "ideastone_campus_advanced/static/src/portal_ui.js"]},
}
