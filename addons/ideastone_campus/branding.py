"""Update the project's branding defaults while preserving custom tenant artwork."""

import base64
import re
from hashlib import sha1

from odoo.tools import file_open

TITLE = "Ideastone Campus ERP"
DEMO_COMPANY = "Ideastone Demo Engineering College"
LEGACY_NAME = re.compile(r"\b(?:vcet|velalar college of engineering (?:and|&) technology)\b", re.IGNORECASE)

# Fingerprints of the previous project wordmarks, shield and app icons.
LEGACY_ARTWORK = {
    "96f2bbe5aaaf30c50d7398b88fcdc22633d06cc2",
    "ca6c26b54fb54b6b328a0a77316ecf3f57ae64bc",
    "6efc1b7cf44a3a2cdb326e0de0b7345a92e641e7",
    "62944dc0c3770a35e5433487c93d76b5c8809f38",
    "3804513e4bd38969d9893d21b1c1b86dbb4f42bf",
    "5d52ddb18b0fe98f1c2ed65e5f7515b918f8e3c3",
    "2e44dc91bc2821a7e0444557c2d9faf6c1fdfeb3",
    "b4b31bdb1e5992a2de66cbc8b0a1a7754fbd0dc7",
    "4b8fe84385ead00590ee45845bed4745218a5c12",
    "52af42ca6a21b47d38e43834f3e6bfac1e0190ce",
    "a6d4cc1f6fb8096fcf9183767eee9372e43b54dd",
    "8924658785f686a916a364d3e61185601712f51f",
}
OPENEDUCAT_COMPANY_LOGO = "84543dd804e367f67d81c588883f996d5fd6f5dc"
OPENEDUCAT_WEBSITE_ICON = "f3e2c54a90e699964e2729f1fb5b3b287c00454f"


def _asset(path):
    with file_open(f"ideastone_campus/static/src/img/{path}", "rb") as image:
        return base64.b64encode(image.read())


def _checksum(image):
    return sha1(base64.b64decode(image)).hexdigest() if image else None


def _rename_preview_inventory(company, old_name, new_name):
    if "preview" not in old_name.lower():
        return
    env = company.env
    if "stock.warehouse" in env:
        warehouses = env["stock.warehouse"].with_company(company).with_context(active_test=False)
        warehouse = warehouses.search([
            ("company_id", "=", company.id), ("name", "=", old_name),
        ], limit=1)
        if warehouse and warehouse.code.strip().lower() == "vcet":
            siblings = warehouses.search([("company_id", "=", company.id), ("id", "!=", warehouse.id)])
            codes = set(siblings.mapped("code"))
            code = next((code for code in ("IDEA", "IDEAS", "WH") if code not in codes), None)
            if code and new_name not in siblings.mapped("name"):
                previous_prefix = f"{warehouse.code}: "
                warehouse.write({"name": new_name, "code": code})
                routes = env["stock.route"].with_context(active_test=False).search([
                    ("company_id", "=", company.id), ("name", "=", f"{old_name}: Cross-Dock"),
                ])
                routes.write({"name": f"{new_name}: Cross-Dock"})
                rules = env["stock.rule"].with_context(active_test=False).search([
                    ("warehouse_id", "=", warehouse.id), ("name", "=like", f"{previous_prefix}%"),
                ])
                for rule in rules:
                    rule.name = f"{code}: {rule.name.removeprefix(previous_prefix)}"
    sequences = env["ir.sequence"].with_context(active_test=False)
    scrap = sequences.search([
        ("company_id", "=", company.id), ("code", "=", "stock.scrap"),
        ("name", "=", f"{old_name} Sequence scrap"),
    ])
    scrap.write({"name": f"{new_name} Sequence scrap"})
    receipts = sequences.search([
        ("company_id", "=", company.id), ("code", "=", "campus.receipt"), ("prefix", "=", "VCET-FEE/%(year)s/"),
    ])
    receipts.write({"prefix": "CAMPUS-FEE/%(year)s/"})


def _rename_principal_staff_samples(company):
    if "op.faculty" not in company.env:
        return
    staff = company.env["op.faculty"].with_company(company).with_context(active_test=False, tracking_disable=True)
    if "campus_staff_code" not in staff._fields:
        return
    faculty = staff.search([
        ("partner_id.company_id", "=", company.id), ("campus_staff_code", "=like", "PS-VCET-%"),
    ])
    for member in faculty:
        new_code = member.campus_staff_code.replace("PS-VCET-", "PS-CAMPUS-", 1)
        if not staff.search_count([("campus_staff_code", "=", new_code)]):
            member.campus_staff_code = new_code
        if (member.partner_id.email or "").lower().endswith("@vcet.edu"):
            member.partner_id.email = member.partner_id.email.rsplit("@", 1)[0] + "@campus.example"
        if (member.emp_id.work_email or "").lower().endswith("@vcet.edu"):
            member.emp_id.work_email = member.emp_id.work_email.rsplit("@", 1)[0] + "@campus.example"


def _rename_library_samples(env):
    for key in ("user", "partner"):
        record = env.ref(f"faculty_library_preview.{key}", raise_if_not_found=False)
        if record and record.exists() and record.email == "andre.santos@vcet.example":
            record.with_context(tracking_disable=True).email = "andre.santos@campus.example"
    faculty = env.ref("faculty_library_preview.faculty", raise_if_not_found=False)
    if faculty and faculty.exists() and faculty.campus_staff_code == "VCET-F-042":
        if not faculty.with_context(active_test=False).search_count([("campus_staff_code", "=", "CAMPUS-F-042")]):
            faculty.campus_staff_code = "CAMPUS-F-042"


def _is_sample(company):
    """Only demonstration and preview colleges may lose a legacy college name."""
    name = (company.name or "").lower()
    if company.name == DEMO_COMPANY or "preview" in name or "demo" in name:
        return True
    company.env.flush_all()
    cr = company.env.cr
    # ideastone_erp defines the flag and may not be loaded yet during this module's upgrade.
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'res_company' AND column_name = 'campus_demo'")
    if not cr.fetchone():
        return False
    cr.execute("SELECT campus_demo FROM res_company WHERE id = %s", [company.id])
    row = cr.fetchone()
    return bool(row and row[0])


def apply_branding(env):
    companies = env["res.company"].with_context(active_test=False, bin_size=False)
    # A real college whose own name matches the legacy pattern keeps its name, logo and website.
    protected = companies.search([]).filtered(
        lambda company: LEGACY_NAME.search(company.name or "") and not _is_sample(company))
    config = env["ir.config_parameter"].sudo()
    title = config.get_param("web.window_title") or ""
    if not title or title == "Ideastone Campus" or (LEGACY_NAME.search(title) and not protected):
        config.set_param("web.window_title", TITLE)

    logo = _asset("ideastone-logo.png")
    project_companies = companies.browse()
    for company in companies.search([]) - protected:
        old_name = company.name
        name = LEGACY_NAME.sub("Ideastone", old_name)
        project_default = old_name == DEMO_COMPANY or name != old_name
        checksum = _checksum(company.logo)
        values = {}
        if name != old_name:
            _rename_preview_inventory(company, old_name, name)
            if old_name == "VCET Principal Staff Preview":
                _rename_principal_staff_samples(company)
            values["name"] = name
        if checksum in LEGACY_ARTWORK or project_default and (
            company.uses_default_logo or checksum == OPENEDUCAT_COMPANY_LOGO
        ):
            values["logo"] = logo
        if values:
            company.write(values)
        if project_default:
            project_companies |= company

    if "website" in env:
        favicon = _asset("icons/favicon.ico")
        for website in env["website"].with_context(bin_size=False).search([]):
            if website.company_id in protected:
                continue
            values = {}
            name = LEGACY_NAME.sub("Ideastone", website.name)
            project_default = name != website.name or website.company_id in project_companies
            if name != website.name:
                values["name"] = name
            if _checksum(website.logo) in LEGACY_ARTWORK or project_default and (
                not website.logo or website.logo == website._default_logo()
            ):
                values["logo"] = logo
            favicon_checksum = _checksum(website.favicon)
            if favicon_checksum in LEGACY_ARTWORK or project_default and (
                not website.favicon or website.favicon == website._default_favicon()
                or favicon_checksum == OPENEDUCAT_WEBSITE_ICON
            ):
                values["favicon"] = favicon
            if values:
                website.write(values)

    _rename_library_samples(env)
