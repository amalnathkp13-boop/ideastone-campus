{
    "name": "Ideastone Campus Services",
    "summary": "Evidence, scholarships, bank matching, offline attendance and verified documents",
    "version": "17.0.1.0.1",
    "license": "OPL-1",
    "depends": ["ideastone_erp"],
    "auto_install": True,
    "data": [
        "security/ir.model.access.csv", "security/rules.xml", "views/evidence.xml",
        "views/scholarship.xml", "views/bank.xml", "views/documents.xml",
        "views/portal.xml", "views/menus.xml",
    ],
    "assets": {"web.assets_backend": [
        "ideastone_campus_services/static/src/queue.js",
        "ideastone_campus_services/static/src/attendance.js",
        "ideastone_campus_services/static/src/attendance.xml",
        "ideastone_campus_services/static/src/services.scss",
    ]},
}
