use fframes::fframes_logger::FFramesLoggerVariant;
use fframes::ffmpeg_sys_fframes::AVPixelFormat::{AV_PIX_FMT_NV12, AV_PIX_FMT_YUV420P};
use fframes::{AudioMap, Duration, EncoderOptions, FFramesContext, Frame, RenderOptions, Svgr, Video};
use fframes_skia_renderer::{SkiaCpuCtx, SkiaFFramesRenderer, SkiaPipelineConfig, vulkan::SkiaVulkanCtx};
use std::error::Error;
use std::path::{Path, PathBuf};

struct Baseline<const W: usize, const H: usize, const FPS: usize> {
    duration: usize,
    details: String,
}

impl<const W: usize, const H: usize, const FPS: usize> Video for Baseline<W, H, FPS> {
    const WIDTH: usize = W;
    const HEIGHT: usize = H;
    const FPS: usize = FPS;

    fn duration(&self) -> Duration<'_> {
        Duration::Frames(self.duration * FPS)
    }

    fn audio(&self) -> AudioMap<'_> {
        AudioMap::none()
    }

    fn render_frame(&self, frame: Frame, _context: &FFramesContext) -> Svgr<'_> {
        let w = W as f64;
        let h = H as f64;
        let top = frame.index as f64 / (self.duration * FPS) as f64;
        let horizontal = 0.11 + 0.13 * (1.0 - (2.0 * top - 1.0).abs());
        let scale = w.min(h);
        fframes::svgr!(
            <svg xmlns="http://www.w3.org/2000/svg" width={W} height={H}>
                <rect width={W} height={H} fill="#121722"/>
                <rect x={0.08*w} y={0.15*h} width={0.84*w} height={0.70*h} fill="none"
                      stroke="#475570" stroke-width="3"/>
                <rect x={0.11*w} y={0.23*h} width={0.14*w} height={0.012*h} fill="#FFCD56"/>
                <text x={horizontal*w} y={0.39*h} font-family="Segoe UI"
                      font-weight="bold" font-size={0.079*scale} fill="#FFFFFF">"ARKUS / BASELINE"</text>
                <text x={0.11*w} y={0.55*h} font-family="Consolas"
                      font-size={0.042*scale} fill="#B5C4DE">{self.details.as_str()}</text>
                <text x={0.11*w} y={0.67*h} font-family="Segoe UI"
                      font-size={0.035*scale} fill="#FFCD56">"LOCAL COMPOSITION"</text>
            </svg>
        )
    }
}

fn render<const W: usize, const H: usize, const FPS: usize>(
    backend: &str,
    encoder: &str,
    duration: usize,
    output: &Path,
) -> Result<(), Box<dyn Error>> {
    let video = Baseline::<W, H, FPS> {
        duration,
        details: format!("{W} x {H}  /  {FPS} FPS"),
    };
    let staging = output.with_extension("chunks");
    let software = [("crf", "21"), ("preset", "veryfast"), ("threads", "2")];
    let quick_sync = [("global_quality", "21"), ("preset", "fast")];
    let (preferred, params, pixel_format) = match encoder {
        "software" => ("libx264", software.as_slice(), AV_PIX_FMT_YUV420P),
        "qsv" => ("h264_qsv", quick_sync.as_slice(), AV_PIX_FMT_NV12),
        _ => return Err("Unsupported encoder".into()),
    };
    let options = RenderOptions {
        tmp_files_directory: Some(&staging),
        logger: FFramesLoggerVariant::Silent,
        load_system_fonts: true,
        video_encoder_options: EncoderOptions {
            preferred_encoder: Some(preferred),
            codec_params: Some(params),
            pixel_format,
            gop_size: (FPS * 2) as i32,
            ..Default::default()
        },
        ..Default::default()
    };
    let skia = SkiaPipelineConfig {
        encoder_threads: 4,
        ..Default::default()
    };
    match backend {
        "cpu" => fframes::render(output, &video,
            fframes::cpu::CpuRenderingBackend { concurrency: 4, ..Default::default() }, &options)?,
        "skia-cpu" => {
            let context = SkiaCpuCtx::new(W, H);
            fframes::render(output, &video, SkiaFFramesRenderer::new(skia, &context), &options)?;
        }
        "gpu" => {
            let context = SkiaVulkanCtx::new(W, H)?;
            fframes::render(output, &video, SkiaFFramesRenderer::new(skia, &context), &options)?;
        }
        _ => return Err("Unsupported renderer".into()),
    }
    Ok(())
}

fn main() -> Result<(), Box<dyn Error>> {
    let argv: Vec<_> = std::env::args().skip(1).collect();
    let [case, backend, encoder, seconds, output] = argv.as_slice() else {
        return Err("Usage: arkus-native-benchmark <720p30|1080p30|1080p60|portrait30> <cpu|skia-cpu|gpu> <software|qsv> <seconds> <output>".into());
    };
    let seconds: usize = seconds.parse()?;
    if !(1..=120).contains(&seconds) {
        return Err("Duration must be 1–120 seconds".into());
    }
    let output = PathBuf::from(output);
    match case.as_str() {
        "720p30" => render::<1280, 720, 30>(backend, encoder, seconds, &output),
        "1080p30" => render::<1920, 1080, 30>(backend, encoder, seconds, &output),
        "1080p60" => render::<1920, 1080, 60>(backend, encoder, seconds, &output),
        "portrait30" => render::<1080, 1920, 30>(backend, encoder, seconds, &output),
        _ => Err("Unsupported case".into()),
    }
}
