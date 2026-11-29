// Backend API base URL. Defaults to the same-origin "/api" path, which works both
// behind the Vite dev proxy (see vite.config.ts) and when the backend serves the
// built frontend. Override with VITE_API_BASE_URL for split deployments.
const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '');

export type OutputFormat = 'mp4' | 'mp4_h264' | 'webm' | 'mp3' | 'wav';

export interface DownloadRequest {
    url: string;
    startTime?: string;
    endTime?: string;
    isVertical?: boolean;
    format?: OutputFormat;
}

export type TaskState = 'queued' | 'downloading' | 'processing' | 'completed' | 'failed';

export interface TaskStatus {
    status: TaskState;
    progress: number;
    title?: string | null;
    error?: string | null;
}

export class ApiError extends Error {
    readonly status: number;

    constructor(message: string, status: number) {
        super(message);
        this.name = 'ApiError';
        this.status = status;
    }
}

/** Turn FastAPI error payloads (string or validation-error list) into a readable message. */
function describeError(body: unknown, fallback: string): string {
    const detail = (body as { detail?: unknown } | null)?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
        return detail
            .map((d: { msg?: string }) => (d.msg ?? '').replace(/^Value error, /, ''))
            .filter(Boolean)
            .join('. ') || fallback;
    }
    return fallback;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
    let response: Response;
    try {
        response = await fetch(`${BASE_URL}${path}`, init);
    } catch {
        throw new ApiError("Can't reach the server. Make sure the backend is running.", 0);
    }
    const body = await response.json().catch(() => null);
    if (!response.ok) {
        throw new ApiError(describeError(body, `Request failed (${response.status})`), response.status);
    }
    return body as T;
}

export const downloadVideo = async (req: DownloadRequest, signal?: AbortSignal): Promise<string> => {
    const data = await request<{ task_id: string }>('/download', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
        signal,
    });
    return data.task_id;
};

export const fetchTaskStatus = (taskId: string, signal?: AbortSignal): Promise<TaskStatus> =>
    request<TaskStatus>(`/status/${encodeURIComponent(taskId)}`, { signal });

export const getDownloadUrl = (taskId: string): string =>
    `${BASE_URL}/file/${encodeURIComponent(taskId)}`;
