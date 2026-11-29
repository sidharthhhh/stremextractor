import type { TaskStatus } from '../api/client';
import { CheckCircle2, AlertCircle, Loader2 } from 'lucide-react';

interface Props {
    status: TaskStatus;
    downloadUrl: string;
    onReset: () => void;
}

const MESSAGES: Record<TaskStatus['status'], string> = {
    queued: 'Waiting in queue...',
    downloading: 'Downloading video...',
    processing: 'Processing with FFmpeg...',
    completed: 'Extraction complete! Your download should start automatically.',
    failed: 'Failed to extract video.',
};

export function ProgressTracker({ status, downloadUrl, onReset }: Props) {
    const isFinished = status.status === 'completed';
    const isFailed = status.status === 'failed';
    const isActive = !isFinished && !isFailed;
    const progress = Math.min(100, Math.max(0, status.progress));

    return (
        <div className="flex flex-col items-center justify-center py-8 space-y-6" aria-live="polite">

            <div className="relative">
                <div className={`absolute inset-0 rounded-full blur-xl opacity-50 ${isFinished ? 'bg-green-500' : isFailed ? 'bg-red-500' : 'bg-purple-500'} animate-pulse`} />
                <div className="relative w-20 h-20 bg-white/10 backdrop-blur-xl border border-white/20 rounded-full flex items-center justify-center shadow-2xl">
                    {isFinished ? (
                        <CheckCircle2 className="w-10 h-10 text-green-400" />
                    ) : isFailed ? (
                        <AlertCircle className="w-10 h-10 text-red-400" />
                    ) : (
                        <Loader2 className="w-10 h-10 text-purple-400 animate-spin" />
                    )}
                </div>
            </div>

            <div className="text-center space-y-2 max-w-md">
                <h3 className="text-lg font-medium text-white">{MESSAGES[status.status]}</h3>
                {status.title && (
                    <p className="text-sm text-slate-300 truncate" title={status.title}>{status.title}</p>
                )}
                {isActive && (
                    <p className="text-sm text-purple-200/60 font-mono">
                        {status.status.toUpperCase()} · {progress.toFixed(0)}%
                    </p>
                )}
                {isFailed && status.error && (
                    <p className="text-sm text-red-300/90 break-words">{status.error}</p>
                )}
            </div>

            {isActive && (
                <div
                    className="w-full max-w-sm h-2 bg-white/5 rounded-full overflow-hidden border border-white/5"
                    role="progressbar"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={Math.round(progress)}
                >
                    <div
                        className="h-full bg-gradient-to-r from-purple-500 to-indigo-500 transition-all duration-300 ease-out"
                        style={{ width: `${Math.max(5, progress)}%` }}
                    />
                </div>
            )}

            {isFinished && (
                <a href={downloadUrl} className="text-xs text-purple-300 hover:text-white underline underline-offset-4">
                    Download didn't start? Click here
                </a>
            )}

            {!isActive && (
                <button
                    onClick={onReset}
                    className="mt-2 px-6 py-2.5 rounded-lg bg-white/10 hover:bg-white/20 border border-white/10 text-sm font-medium text-white transition-all backdrop-blur-md"
                >
                    {isFailed ? 'Try Again' : 'Extract Another Video'}
                </button>
            )}

        </div>
    );
}
