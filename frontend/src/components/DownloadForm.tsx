import { useState } from 'react';
import type { DownloadRequest, OutputFormat } from '../api/client';
import { Youtube, Settings2, Download, Crop, Clock, AlertCircle } from 'lucide-react';

// Seconds, MM:SS or HH:MM:SS with optional fractional seconds (mirrors backend validation).
const TIME_PATTERN = String.raw`(\d+:)?(\d+:)?\d+(\.\d+)?`;
const AUDIO_FORMATS: OutputFormat[] = ['mp3', 'wav'];

interface Props {
    onSubmit: (data: DownloadRequest) => void;
    isLoading: boolean;
    error?: string | null;
}

export function DownloadForm({ onSubmit, isLoading, error }: Props) {
    const [url, setUrl] = useState('');
    const [showAdvanced, setShowAdvanced] = useState(false);

    const [startTime, setStartTime] = useState('');
    const [endTime, setEndTime] = useState('');
    const [isVertical, setIsVertical] = useState(false);
    const [format, setFormat] = useState<OutputFormat>('mp4');
    const isAudio = AUDIO_FORMATS.includes(format);

    const handleSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        const trimmedUrl = url.trim();
        if (!trimmedUrl || isLoading) return;

        onSubmit({
            url: trimmedUrl,
            startTime: startTime.trim() || undefined,
            endTime: endTime.trim() || undefined,
            isVertical: isVertical && !isAudio,
            format,
        });
    };

    return (
        <form onSubmit={handleSubmit} className="space-y-6">
            <div className="space-y-2">
                <label className="text-sm font-medium text-purple-100/80 flex items-center gap-2">
                    <Youtube className="w-4 h-4" /> Video URL
                </label>
                <div className="relative">
                    <input
                        type="url"
                        required
                        placeholder="Paste YouTube, X, TikTok, or Instagram link..."
                        value={url}
                        onChange={(e) => setUrl(e.target.value)}
                        className="w-full bg-white/5 border border-white/10 rounded-xl px-4 py-3.5 text-white placeholder-white/30 focus:outline-none focus:ring-2 focus:ring-purple-500/50 transition-all font-medium"
                    />
                </div>
            </div>

            <div className="pt-2">
                <button
                    type="button"
                    onClick={() => setShowAdvanced(!showAdvanced)}
                    className="text-xs text-purple-300 hover:text-white flex items-center gap-1.5 transition-colors"
                >
                    <Settings2 className="w-3.5 h-3.5" />
                    {showAdvanced ? 'Hide advanced options' : 'Show advanced options'}
                </button>
            </div>

            {showAdvanced && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 p-4 rounded-xl border border-white/10 bg-white/5 backdrop-blur-sm">

                    {/* Trimming */}
                    <div className="space-y-3">
                        <h4 className="text-xs font-semibold text-purple-200 uppercase tracking-wider flex items-center gap-1">
                            <Clock className="w-3.5 h-3.5" /> Trimming
                        </h4>
                        <div className="grid grid-cols-2 gap-2">
                            <input type="text" inputMode="decimal" pattern={TIME_PATTERN} title="Seconds, MM:SS or HH:MM:SS" aria-label="Start time" placeholder="Start (e.g. 00:01:30)" value={startTime} onChange={(e) => setStartTime(e.target.value)} className="w-full bg-black/20 border border-white/5 rounded-lg px-3 py-2 text-sm text-white placeholder-white/20 focus:outline-none focus:border-purple-500/50 transition-colors" />
                            <input type="text" inputMode="decimal" pattern={TIME_PATTERN} title="Seconds, MM:SS or HH:MM:SS" aria-label="End time" placeholder="End (e.g. 00:02:00)" value={endTime} onChange={(e) => setEndTime(e.target.value)} className="w-full bg-black/20 border border-white/5 rounded-lg px-3 py-2 text-sm text-white placeholder-white/20 focus:outline-none focus:border-purple-500/50 transition-colors" />
                        </div>
                    </div>

                    {/* Formatting */}
                    <div className="space-y-3">
                        <h4 className="text-xs font-semibold text-purple-200 uppercase tracking-wider flex items-center gap-1">
                            <Crop className="w-3.5 h-3.5" /> Video Shape
                        </h4>
                        <div className="flex items-center gap-2">
                            <input 
                                type="checkbox" 
                                id="isVertical" 
                                checked={isVertical && !isAudio}
                                disabled={isAudio}
                                onChange={(e) => setIsVertical(e.target.checked)}
                                className="w-4 h-4 rounded border-white/20 bg-black/20 text-purple-500 focus:ring-purple-500/50" 
                            />
                            <label htmlFor="isVertical" className="text-sm text-white/90">
                                Convert to Shorts/Reels format (9:16 vertical crop)
                            </label>
                        </div>
                    </div>

                    {/* Format Options */}
                    <div className="space-y-3 md:col-span-2 pt-2 border-t border-white/10">
                        <label className="text-xs font-semibold text-purple-200 uppercase tracking-wider block">
                            Output Format
                        </label>
                        <select
                            value={format}
                            onChange={(e) => setFormat(e.target.value as OutputFormat)}
                            aria-label="Output format"
                            className="w-full bg-black/20 border border-white/5 rounded-lg px-3 py-2.5 text-sm text-white focus:outline-none focus:border-purple-500/50 transition-colors cursor-pointer appearance-none"
                        >
                            <option value="mp4" className="bg-gray-900">MP4 (Default - Best Quality)</option>
                            <option value="mp4_h264" className="bg-gray-900">MP4 (H.264/AAC - X/Twitter Compatible)</option>
                            <option value="webm" className="bg-gray-900">WebM (VP9/Opus - Best for Web)</option>
                            <option value="mp3" className="bg-gray-900">MP3 (Audio Only)</option>
                            <option value="wav" className="bg-gray-900">WAV (Audio Only - Lossless)</option>
                        </select>
                    </div>

                </div>
            )}

            {error && (
                <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">
                    <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                    <span>{error}</span>
                </div>
            )}

            <button
                type="submit"
                disabled={isLoading || !url}
                className="relative w-full overflow-hidden rounded-xl bg-gradient-to-r from-purple-500 to-indigo-600 p-[1px] group transition-all duration-300 hover:shadow-[0_0_2rem_-0.5rem_#8b5cf6] disabled:opacity-50 disabled:cursor-not-allowed"
            >
                <span className="absolute inset-0 bg-gradient-to-r from-purple-500 to-indigo-600 opacity-0 group-hover:opacity-100 transition-opacity" />
                <div className="relative bg-black/20 backdrop-blur-sm rounded-xl px-6 py-4 flex items-center justify-center gap-2 font-medium text-white transition-all group-hover:bg-transparent">
                    {isLoading ? (
                        <div className="w-5 h-5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    ) : (
                        <>
                            <Download className="w-5 h-5" />
                            <span>Extract & Download</span>
                        </>
                    )}
                </div>
            </button>
        </form>
    );
}
