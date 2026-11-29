import { useEffect, useState } from 'react';
import { ApiError, fetchTaskStatus } from '../api/client';
import type { TaskStatus } from '../api/client';

const POLL_INTERVAL_MS = 1000;
const MAX_CONSECUTIVE_ERRORS = 5;
const INITIAL_STATUS: TaskStatus = { status: 'queued', progress: 0 };

/**
 * Poll a task until it reaches a terminal state. Uses chained timeouts (never
 * overlapping requests), aborts in-flight requests on unmount/task change, and
 * tolerates a few transient network errors before giving up.
 */
export function useTaskPolling(taskId: string | null): TaskStatus | null {
    // State is keyed by task id so a stale status never leaks into a new task.
    const [state, setState] = useState<{ taskId: string; status: TaskStatus } | null>(null);

    useEffect(() => {
        if (!taskId) return;

        const controller = new AbortController();
        let timer: number | undefined;
        let errors = 0;
        const set = (status: TaskStatus) => setState({ taskId, status });

        const poll = async () => {
            try {
                const next = await fetchTaskStatus(taskId, controller.signal);
                errors = 0;
                set(next);
                if (next.status === 'completed' || next.status === 'failed') return;
            } catch (e) {
                if (controller.signal.aborted) return;
                const lost = e instanceof ApiError && e.status === 404;
                if (lost || ++errors >= MAX_CONSECUTIVE_ERRORS) {
                    set({
                        status: 'failed',
                        progress: 0,
                        error: lost
                            ? 'The server lost track of this job (it may have restarted). Please try again.'
                            : e instanceof Error ? e.message : 'Lost connection to the server.',
                    });
                    return;
                }
            }
            timer = window.setTimeout(poll, POLL_INTERVAL_MS);
        };

        poll();
        return () => {
            controller.abort();
            window.clearTimeout(timer);
        };
    }, [taskId]);

    if (!taskId) return null;
    return state?.taskId === taskId ? state.status : INITIAL_STATUS;
}
