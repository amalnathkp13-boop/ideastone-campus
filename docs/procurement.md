# Indent & Procurement

Integrated addon: `addons/ideastone_procurement` (Odoo 17). The module extends the existing `campus.purchase.request`; it does not introduce a second indent, vendor, product, tax, or purchase-order system.

## Workflow

```mermaid
flowchart LR
    A[Faculty event or department purchase request] --> B[HOD approval]
    B --> C[Principal approval]
    C --> D[Management approval]
    D --> R[HOD raises numbered indent]
    R --> F[Originating faculty collects at least three Indian quotes]
    F --> H[Management compares and selects a vendor]
    H --> I[Management creates native purchase order with selected terms]
    I --> J[Existing purchase, receipt and accounting workflows]
```

Return/rejection requires a reason. Returning or recalling an indent immediately starts a new revision, so previous signatures cannot authorize changed requirements. Quotation corrections retain the approved indent revision but create a new immutable quotation version. Management must make a fresh vendor decision after reopening quotation collection.

Authenticated electronic approvals record the account, name, role, timestamp, decision, remarks, revision, content snapshot and SHA-256 digest. They are explicitly **not certified digital signatures**.

## Existing implementation reused and conflicts resolved

* Existing purchase indents previously used department and finance review, with one product and textual alternative quotations. Historical records retain that workflow and their existing authority. New records must use the governed procurement workflow; the previous action opens the new forms and cannot create an ungoverned indent.
* The existing campus-wide reporting guard makes HOD and Principal accounts read-only. The new addon adds a narrow exception for its explicitly checked workflow models; unrelated campus models retain the original guard.
* Laboratories/locations reuse `op.classroom`, assets reuse `maintenance.equipment`, vendors reuse `res.partner`, and product/UoM/tax/payment terms use their native models. Minimal read-only catalogue grants let requesters, Managers and Purchasing resolve laboratory names. New grants use college-scoped record rules.
* `purchase.order` and its standard receipt/invoice workflow are retained. Order preparation creates a draft native order, not an inventory receipt or a payment.

## Role mapping and configuration

| Responsibility | Existing group / capability |
|---|---|
| Authorized requester / lab in-charge | New opt-in `ideastone_procurement.group_requester` |
| HOD | `ideastone_erp.group_mvp_hod` |
| Manager | `ideastone_erp.group_manager` |
| Principal | `ideastone_principal.group_principal` |
| Management | `ideastone_erp.group_mvp_owner` |
| Quote collection | Assigned originating faculty requester |
| Order preparation | Designated Management with native `purchase.group_purchase_user` |
| Policy administrator | Existing `base.group_system` |

No production users, credentials, departments or authority identities are created by installation. The administrator grants requester capability to the appropriate staff and creates one policy per college/department using **Authorities & policy**. A system administrator can also open `ideastone_procurement.action_policy` directly.

Each department policy names three separate accounts for HOD, Principal and Management. The HOD must belong to the department, and the designated Management account needs the existing Odoo Purchase User permission. The optional Manager field supports earlier records. Authorities and the non-lowest-selection policy are frozen at submission. Faculty submit department or campus-event requests, including product, description, quantity and estimated unit price. Event requests include an event name.

Institutional choices are explicit settings:

* **Non-lowest vendor selection:** disabled by default. Enabling it for future submissions still requires written justification.
* **Charges product:** an administrator selects a purchasable service product before an order containing freight/additional charges can be prepared.
* **Authority assignments and requester grants:** deliberately unconfigured for production; submission is blocked until configured. Mandatory stages cannot be disabled or reordered through the UI.

Company, department and employee data use the existing records. Missing staff–department mappings must be corrected in the staff directory. Existing vendor master data remains the source of supplier identity; contacts under one commercial entity cannot count as different vendors.

## Models

| Model | Purpose |
|---|---|
| `campus.purchase.request` (extended) | Multi-item indent, current revision, authority snapshot, assignment, selected quote, native PO reference |
| `campus.procurement.line` | Specification, quantity, UoM, native purchase taxes and estimated total |
| `campus.procurement.policy` | Department authorities, non-lowest rule and charges product; tracked configuration changes |
| `campus.procurement.audit` | Immutable decisions and content snapshots; unique signature per indent revision/stage |
| `campus.procurement.quotation` | Original document, commercial terms, validity and quote revisions |
| `campus.procurement.quotation.line` | Frozen approved requirement plus quoted price, discount, taxes and total |
| `campus.procurement.decision` | Permission-checked decision dialog |
| `campus.procurement.export` | Private, temporary CSV download |
| `purchase.order` / `purchase.order.line` (extended) | Immutable indent/quote references, approved line mapping and selected-version snapshot |

Schema changes are additive. The workflow flag defaults to false for historical rows. New governed creation is explicit through the workspace and its action context. Removed requirement lines are archived so previous quotations retain their original references. Existing governed indents keep their earlier approval and collection route. New requests get a REQ reference, and a separate IND reference when the HOD raises the signed request. Each remains attached to the same traceable record.

## States and controls

`draft → hod → principal → management → raise_indent → collecting → vendor_review → vendor_approved → po_created`

Additional states: `returned`, `rejected`, `cancelled`. The existing base `state` is maintained internally for compatibility; it cannot be used to bypass the new stages.

* Draft and returned requirements are editable only by their requester.
* Approvals lock the parent row and validate the caller, stage, department and previous current-version signatures.
* Quotation collection locks the same parent, requires the authorized originating faculty member and at least three distinct eligible Indian vendor organizations.
* Submission requires complete matching product specifications/quantities, offered brand and model, original PDF/PNG/JPEG evidence (maximum 10 MB), valid dates and commercial terms. Draft quotations can be incomplete.
* Expired, superseded, incomplete or nonconforming quotations are excluded from eligible ranking, with reasons shown in comparison. Ranking never selects a vendor automatically.
* A correction preserves the original document and quotation record. Selecting a vendor locks that exact quotation version.
* PO preparation rechecks eligibility, creates native lines/payment terms/taxes/charges, and rejects any mismatch between the native total and approved payable total.
* A row lock plus unique database constraints prevent duplicate signatures and duplicate PO handoffs. Repeat PO actions open the same order.
* Procurement PO prices, quantities, taxes, supplier/currency and source references are protected from manual changes. Standard confirmation, receipt, billing and cancellation remain native. Release schedules delivery from the selected lead time. The PO carries the native accounting payment term and the vendor’s exact instructions for milestones such as advance or on delivery.
* Protected documents cannot be made public, detached, overwritten or deleted after their workflow freezes them. Native attachment access checks are retained.
* Inbox activities and existing mail notifications are used. A missing sender email does not block the workflow; the assigned activity remains available. A daily cron creates one validity alert per quotation version as expiry approaches.

## UI and APIs

The authenticated campus sidebar, top navigation, personal navigation customization and collapse behavior are reused. Eight role-filtered tabs use `ir.actions.client` with `ideastone_procurement.workspace`:

Overview, Requests & indents, Approvals, Quotations, Vendor Comparison, Purchase Orders, Vendor Directory, Reports.

Faculty see their own requests and assigned quotations. They can download a vendor-facing RFQ with the requested specifications and quantities. Submitting offers transfers ownership to Management unless Management returns them for correction. Approval queues show decisions assigned to the authenticated account. Every source query retains the caller's ACLs, company and record rules.

OWL uses the existing authenticated Odoo ORM RPC transport; there are no new public or anonymous endpoints. `campus.procurement.workspace` provides `get_data`, `record_action`, `comparison` and `export_csv`. Workflow methods live on the existing indent model; original document downloads and PDF responses use Odoo's standard protected routes.

The overview displays actual accessible counts, current decisions, collection status and Management-selected procurement value. Estimates, approved value and confirmed native PO commitments are separate measures; unconfirmed orders are not presented as cash expenditure. Native Accounting remains the source of invoices and payments. The register supports department/laboratory/stage/month grouping, pivot and graph views. CSV export neutralizes spreadsheet formula prefixes and limits a single export to 10,000 filtered records.

Native QWeb exports cover the indent and signatures, individual quotation, comparative statement and current Management vendor decision. The existing native PO print remains available in Purchasing.

## Design and review

Visual system: **VCET Campus ERP UI Design Consistency SOP v1.0, UI-001, 5 November 2026**. The saved SOP was read before implementation.

The module reuses the shell and shared variables, with scoped styling only: navy navigation, `#F4F7FB` canvas, white 15 px cards, `#1769E8` actions, dark headings, 24 px desktop page padding, 16–20 px panels, semantic status text, keyboard focus states, reduced-motion support, and horizontal scrolling within tables rather than across the page. Loading, error and empty states are explicit. Preview fixtures are visibly marked as demo data.

Visual exceptions: **none requested**. UI approval remains pending user review. No PR is created before that approval.

## Local validation and preview

Use the existing pinned OpenEduCat submodule and Odoo 17 image. The QA compose project is isolated from the user's existing campus stack, has private Postgres networking, and binds Odoo only to `127.0.0.1:18091`.

```sh
git submodule update --init vendor/openeducat_erp
docker compose -p campus-procurement-qa -f docs/qa/procurement/compose.yml up -d db
docker compose -p campus-procurement-qa -f docs/qa/procurement/compose.yml run --rm -T odoo \
  --db_host=db --db_user=odoo --db_password=procurement-local-qa -d procurement_preview \
  --addons-path=/mnt/ideastone-addons,/mnt/openeducat,/usr/lib/python3/dist-packages/odoo/addons \
  -i ideastone_procurement --without-demo=all --test-enable --test-tags=/ideastone_procurement \
  --stop-after-init --workers=0 --max-cron-threads=0
docker compose -p campus-procurement-qa -f docs/qa/procurement/compose.yml up -d odoo
```

For an existing QA installation, use `-u ideastone_procurement` instead of `-i`. The guarded `docs/qa/procurement/seed.py` must run through `odoo shell` with `PROCUREMENT_QA_ALLOW_SEED=1` and distinct local passwords in `PROCUREMENT_QA_PASSWORDS` (JSON keyed by role) or a generated `PROCUREMENT_QA_PASSWORD` for all demo accounts. It refuses databases other than `procurement_preview` and refuses duplicate fixtures. It is never loaded by the production manifest. The preview creates lab faculty, events faculty, HOD, Principal, and Management demo accounts. Main databases use existing ERP accounts with department and procurement permissions. It emits nonsecret action/user/record metadata for `fixture.json`.

`docs/qa/procurement/browser.cjs` requires Playwright, `PROCUREMENT_QA_OUT` (containing that `fixture.json`) and the same password in its environment. Screenshots, PDFs, credentials and runtime logs remain outside the repository. It checks all actor workspaces, desktop/tablet/mobile rendering, native PDF downloads, and simultaneous independent-session approvals. Its race test advances a demo HOD request, so run it against fresh fixtures when reproducing that test.

`docs/qa/procurement/scroll.cjs` uses the same environment and verifies wheel scrolling across all eight tabs plus a real touch swipe at 390 × 844. The workspace is constrained to the ERP action area's height, with its own vertical scroll container; the sidebar and nested horizontal tables keep their existing behavior. These checks do not change workflow decisions.

The native suite covers 18 cases: full lifecycle and amounts; staged/duplicate approvals; department isolation; immediate revision invalidation; three valid vendors; non-lowest policy/justification; expiry; quotation correction/versioning; document/audit protection; context-default forgery; historical-record compatibility and unchanged unrelated HOD restrictions; exports; native quotation and indent form saves; charge mapping/native PO confirmation; missing-sender activities; transferred HOD or revoked faculty authority; and faculty isolation.

CI keeps the original campus regression suite before installing the new addon, then installs/upgrades procurement and runs its own tests. This verifies both historical behavior and the new mandatory workflow without allowing new legacy submissions.

Normal deployments use the existing `entrypoint-campus.sh` installation/upgrade mechanism, whose default `CAMPUS_MODULES` now includes `ideastone_procurement`. If a deployment overrides that variable, include the new addon explicitly. The institution must configure production role assignments and departmental procurement policies before accepting new indents.
