{
    "name": "IdeaStone Campus Indent & Procurement",
    "version": "17.0.1.2.1",
    "category": "Education",
    "license": "LGPL-3",
    "depends": ["ideastone_principal"],
    "data": [
        "security/procurement.xml", "security/ir.model.access.csv",
        "data/procurement.xml", "views/procurement.xml", "report/procurement.xml",
    ],
    "assets": {"web.assets_backend": [
        "ideastone_procurement/static/src/js/workspace.js",
        "ideastone_procurement/static/src/js/request_form.js",
        "ideastone_procurement/static/src/js/decision_field.js",
        "ideastone_procurement/static/src/xml/workspace.xml",
        "ideastone_procurement/static/src/scss/workspace.scss",
    ]},
    "application": True,
    "installable": True,
}
