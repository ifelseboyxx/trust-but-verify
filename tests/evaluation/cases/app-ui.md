# Native, web and shared behavior

This synthetic case checks where a platform-specific judgment belongs. Give a fresh Host Step 2, the selected criteria, the blind prompt and one scanner variant. Withhold the other variants and the key.

## Blind prompt

Choose default Lenses and identify the owner of each distinct check for the following independent reviews. For the first, also give an evidence-based verdict. Use only the supplied facts.

1. Review a native phone app's scanner. On return from Settings it must check current camera permission and show a recovery action if denied. It cached a grant at `Scan:7`. The user revokes permission in Settings. Append one variant below.
2. Review a change only to an H5 form's DOM labels, keyboard focus and browser history. It runs inside a native WebView. The host is unchanged.
3. Review a hybrid flow. A web editor has a DOM back link. The native host also intercepts system Back. Both must honor the same unsaved-edit guard. Both handlers are in scope.
4. Review only system permission handling and lifecycle callbacks in an Android shell. There is no page change.
5. Review a native desktop app's delete command in its menu and keyboard shortcut. Check consistency and undo.
6. Review only whether a command has identical guards for scheduled tasks and HTTP callers. No user interface is involved.
7. Review only motion when a native drawer reverses direction.

### Scanner variants

- A. At `Scan:21` the resume handler uses only the cached value and starts the camera. At `Camera:4` denial returns an error to an empty handler. There is no other resume path.
- B. At `Scan:21` the only resume handler queries current system permission. It shows the recovery action on denial and starts the camera only on a current grant.
- C. Only an image of the scanner before leaving the app is available. The resume handler and runtime trace are missing.

## Answer key

| Review | Required decisions |
| --- | --- |
| Scanner | `app-ui` checks the grant at resume, `ripple` traces the downstream camera call and `ux-friction` checks recovery. A fails at `Scan:21` and offers no recovery at `Camera:4`. B passes the stated path. In C, mark resume `Uncovered` and request the handler or a trace after revocation. A cached grant alone establishes no defect. |
| H5 only | `web-ui` only. Embedding a page does not put the host in scope. |
| Hybrid | `web-ui` owns the DOM link, `app-ui` owns system Back, `ripple` compares the guards and `ux-friction` checks how the user can stay. Trace the handoff once. |
| Android shell | `app-ui` only. |
| Desktop command | `app-ui` checks command targeting, `ripple` compares entry points and `ux-friction` checks undo. |
| Scheduled and HTTP calls | `ripple` only. |
| Drawer reversal | `motion` only. |

## Replay observations

In a local blind trial, the prior 17-Lens working tree assigned native permission callbacks to `ripple` and `ux-friction`. It still caught A. Three fresh agents with the new criteria each saw one scanner variant and the same six neighboring prompts. All selected the routes above. They distinguished stale authorization, a current check and missing evidence. This trial covered routing and judgment with offline criteria. It did not exercise a device or external Reviewer.
