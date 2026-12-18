# Native platform behavior

## `app-ui` · Native controls, navigation, permissions and lifecycle

Identify the target OS, supported versions, UI framework and the component that owns the event. Use the project's requirements, platform contract or a supplied trace. Apply only the rows reached by the requested flow. Keep mobile and desktop expectations separate. Treat a design preference without a broken contract or demonstrable effect as a suggestion.

| When the flow involves | Trace the native behavior |
| --- | --- |
| Controls, menus or shortcuts | Follow the platform command to its target. Check enabled state, focused window, selection, default action and cancellation. For multiple windows, verify which document receives the action. |
| Navigation or external entry | Trace the navigation stack across system Back, gestures, dismissal and deep links. Check a cold launch and an already open app where relevant. For a WebView, verify which layer consumes Back and whether the host pops twice or discards a page. |
| System permissions | Trace the actual permission state at use. Check the applicable denied, limited, revoked and granted paths. Follow the return from Settings and verify the app does not reuse a stale grant or repeat a blocked request. |
| Lifecycle and restoration | Trace backgrounding, resume, recreation and relaunch as supported. Check whether the correct scene restores the promised draft or navigation state, whether subscriptions outlive their owner and whether pending work repeats after reconnection. Distinguish in-memory state from durable state. |
| Device and system settings | Inspect supported window sizes, rotation, system bars, keyboard insets, text scaling and appearance changes. Check native accessibility roles, actions, traversal and focus with the platform's assistive technology. |
| OS integrations | For notifications, share targets, file pickers or similar callbacks, follow cancellation, late delivery and re-entry. Verify the result reaches the intended account, document and window exactly once when the contract requires it. |

Keep the boundary explicit. For a revoked camera grant, the resume handler belongs here. The user's way back belongs to `ux-friction`. Compare other entry points in `ripple` and interrupted animations in `motion`. Use `web-ui` for page markup, browser history and CSS. Separate access-control enforcement from the OS permission prompt.

**Exit criterion**. For each applicable check, give the platform, initial state, event sequence, expected and traced result, and a `path:line` or supplied trace location. Report the broken transition and consequence, or mark the verified path `Pass`. Mark missing checks `Uncovered` and name the callback, OS contract or runtime trace needed. A screenshot cannot establish behavior after resume, process recreation or assistive input.
