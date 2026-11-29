import { useEffect, useState } from 'react';
import { DownloadForm } from './components/DownloadForm';
import { ProgressTracker } from './components/ProgressTracker';
import { downloadVideo, getDownloadUrl } from './api/client';
import type { DownloadRequest } from './api/client';
import { useTaskPolling } from './hooks/useTaskPolling';
import { Sparkles, MonitorPlay } from 'lucide-react';

function App() {
  const [taskId, setTaskId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const status = useTaskPolling(taskId);

  // Kick off the browser download once the file is ready. The response is sent
  // as an attachment, so this does not navigate away from the app.
  const completed = status?.status === 'completed';
  useEffect(() => {
    if (completed && taskId) {
      window.location.assign(getDownloadUrl(taskId));
    }
  }, [completed, taskId]);

  const handleDownload = async (request: DownloadRequest) => {
    setSubmitting(true);
    setSubmitError(null);
    try {
      setTaskId(await downloadVideo(request));
    } catch (e) {
      setSubmitError(e instanceof Error ? e.message : 'Failed to start the download.');
    } finally {
      setSubmitting(false);
    }
  };

  const reset = () => {
    setTaskId(null);
    setSubmitError(null);
  };

  return (
    <div className="min-h-screen bg-slate-950 font-sans selection:bg-purple-500/30 text-slate-50 relative overflow-hidden flex flex-col justify-center items-center p-4">
      <div className="absolute top-[-10%] left-[-10%] w-[40%] h-[40%] bg-purple-600/20 blur-[120px] rounded-full pointer-events-none" />
      <div className="absolute bottom-[-10%] right-[-10%] w-[40%] h-[40%] bg-indigo-600/20 blur-[120px] rounded-full pointer-events-none" />

      <main className="w-full max-w-xl relative z-10">
        <div className="text-center mb-10 space-y-4">
          <div className="inline-flex items-center justify-center p-3 bg-white/5 rounded-2xl border border-white/10 backdrop-blur-md mb-2 shadow-2xl">
            <MonitorPlay className="w-8 h-8 text-purple-400" />
          </div>
          <h1 className="text-4xl md:text-5xl font-extrabold tracking-tight">
            Stream<span className="text-transparent bg-clip-text bg-gradient-to-r from-purple-400 to-indigo-400">Extractor</span>
          </h1>
          <p className="text-lg text-slate-400 flex items-center justify-center gap-2">
            Local multi-platform video downloading <Sparkles className="w-4 h-4 text-amber-300" />
          </p>
        </div>

        <div className="bg-white/5 backdrop-blur-xl border border-white/10 shadow-2xl rounded-3xl p-6 md:p-8">
          {taskId && status ? (
            <ProgressTracker
              status={status}
              downloadUrl={getDownloadUrl(taskId)}
              onReset={reset}
            />
          ) : (
            <DownloadForm onSubmit={handleDownload} isLoading={submitting} error={submitError} />
          )}
        </div>

        <div className="mt-8 text-center text-sm text-slate-500 font-medium">
          Downloads are processed locally on your machine.
        </div>
      </main>
    </div>
  );
}

export default App;
