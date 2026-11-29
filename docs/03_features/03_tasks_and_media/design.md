[[ navbar | muse2apiv2 | Overview | Accounts | API & Keys | Tasks & Media* | Settings ]]

::: columns-2
::: column Sidebar {span-1}

- Overview
- Accounts
- API & Keys
- **Tasks & Media**
- Settings
  :::

::: column Main Content {span-4}

# Tasks & Media

::: tabs
::: tab Tasks History
::: row {between}
[Type: All v] [Status: All v]
[Clear Completed]{outline}
:::

| Task ID    | Type  | Input                                 | Model      | Account | Status                 | Requested At        | Latency | Output           | Actions                          |
| ---------- | ----- | ------------------------------------- | ---------- | ------- | ---------------------- | ------------------- | ------- | ---------------- | -------------------------------- |
| `tsk_9a12` | video | A cinematic drone shot over mountains | muse-video | muse-01 | ((completed)){success} | 2026-11-29 22:40:12 | 42.1s   | [View MP4]{link} | [View]{outline} [Delete]{danger} |
| `tsk_9a11` | image | Sunset over Hanoi                     | muse-image | muse-02 | ((running)){warning}   | 2026-11-29 22:39:05 | -       | -                | [View]{outline}                  |
| `tsk_9a10` | chat  | Explain quantum computing             | gpt-4o     | muse-01 | ((failed)){danger}     | 2026-11-29 22:35:48 | 3.2s    | Timeout          | [View]{outline} [Delete]{danger} |

::: modal Task Detail (`tsk_9a12`)

- **Type:** `video` | **Model:** `muse-video` | **Status:** ((completed)){success}
- **Input Request:**
  - `prompt`: `"A cinematic drone shot over mountains"`
  - `aspect_ratio`: `"16:9"`
  - `duration`: `5`
    [Copy JSON]{outline} [Close]*
    :::
    :::

::: tab Media Library
::: row {between}
**Storage Used:** 248 MB / 1.00 GB
[Refresh]{outline}
:::

| Filename       | Type      | Size    | Created | Actions                             |
| -------------- | --------- | ------- | ------- | ----------------------------------- |
| `vid_9a12.mp4` | video/mp4 | 4.76 MB | 2m ago  | [Preview]{outline} [Delete]{danger} |
| `img_9a08.png` | image/png | 1.12 MB | 1h ago  | [Preview]{outline} [Delete]{danger} |
| :::            |
| :::            |
| :::            |
| :::            |
