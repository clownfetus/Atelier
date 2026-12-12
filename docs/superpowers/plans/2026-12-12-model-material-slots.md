# Model replacement material slots implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Map a hair swap to named game slots and reuse a donor material in the fit review.

**Architecture:** The existing fit job reports imported groups, current target slots and their assignments. The browser retains the submitted files to run a revised proof without saving. Persist and validate selected donor imports alongside the accepted mesh recipe, and use the existing staged graft writer during proof and export.

**Tech Stack:** Bottle, Blender Python, UAssetTool, vanilla JS, Three.js and Playwright.

**Spec:** docs/superpowers/specs/2026-12-12-model-material-slots.md

- [x] Add failing backend tests for slot and donor validation and preserved choices.
- [x] Resolve user mappings in the Blender importer and stage exact donor imports with guardrails and cooked readback.
- [x] Add the review controls and selected-section preview; prevent a stale proof from being accepted.
- [x] Test a partial hair swap in a disposable project, including native import and export readback.
- [x] Prepare a separate verified feature branch; integrate via a fresh verify-only candidate, with release held.
