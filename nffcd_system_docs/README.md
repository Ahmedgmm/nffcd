# NFFCD System Guide (`nffcd_system_docs`)

Community knowledge-style guide (Odoo `knowledge` is Enterprise). App «دليل النظام».

- Model `nffcd.doc.article`: parent/child tree, `section_id` (top-level part), `sort_key` reading order, HTML body, `company_ids` (empty = all companies).
- Everyone (Internal User) reads; group «محرر دليل النظام» edits (implied by Settings admin).
- Seed articles in `data/doc_articles.xml` are `noupdate="1"`: edits in the app survive upgrades. New seed articles need new XML ids (existing ones are not refreshed on `-u`).
