use fframes::fframes_logger::FFramesLoggerVariant;
use fframes::ffmpeg_sys_fframes::AVPixelFormat::{AV_PIX_FMT_NV12, AV_PIX_FMT_YUV420P};
use fframes::media::{ImageData, PreloadedAudioData, VideoMedia};
use fframes::{
    AudioData, AudioMap, AudioMixOptions, AudioTimestamp, AudioTrack, Duration, DynamicMediaProvider,
    EncoderOptions, FFramesContext, FFramesSyncedVideoFrame, Frame, LimiterOptions, RawFontData,
    RenderOptions, SampleSize, Svgr, SyncVideoFrameInput, Video, VisualizeFrameInput,
};
use fframes_skia_renderer::{SkiaFFramesRenderer, SkiaPipelineConfig, vulkan::SkiaVulkanCtx};
use serde::Deserialize;
use std::collections::HashMap;
use std::error::Error;
use std::fs;
use std::fs::File;
use std::path::{Path, PathBuf};
use std::sync::Arc;

#[derive(Debug, Deserialize)]
struct Storyboard {
    width: usize,
    height: usize,
    fps: usize,
    frames: usize,
    quality: usize,
    encoder: String,
    #[serde(default = "default_codec")]
    codec: String,
    #[serde(default)]
    audio_ducking: bool,
    #[serde(default)]
    media: MediaManifest,
    #[serde(default)]
    audio: Vec<AudioCue>,
    scenes: Vec<Scene>,
}

fn default_codec() -> String {
    "h264".to_string()
}

#[derive(Debug, Default, Deserialize)]
struct MediaManifest {
    #[serde(default)]
    images: HashMap<String, String>,
    #[serde(default)]
    videos: HashMap<String, String>,
    #[serde(default)]
    audio: HashMap<String, String>,
    #[serde(default)]
    fonts: Vec<FontEntry>,
}

#[derive(Debug, Deserialize)]
struct FontEntry {
    name: String,
    path: String,
}

#[derive(Debug, Deserialize)]
struct AudioCue {
    src: String,
    start: f64,
    end: f64,
    #[serde(default)]
    offset: f64,
    #[serde(default = "default_one")]
    volume: f64,
    #[serde(default)]
    fade_in: f64,
    #[serde(default)]
    fade_out: f64,
    #[serde(default)]
    role: String,
}

#[derive(Debug, Deserialize)]
struct Scene {
    first: usize,
    end: usize,
    background: String,
    fade_frames: usize,
    layers: Vec<Layer>,
}

#[derive(Debug, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
enum Layer {
    Text {
        start: f64,
        end: f64,
        positions: Vec<Position>,
        content: String,
        size: f64,
        color: String,
        family: String,
        weight: u16,
        anchor: String,
        animation: String,
        #[serde(default = "default_easing")]
        easing: String,
        #[serde(default)]
        box_color: Option<String>,
        #[serde(default = "default_box_opacity")]
        box_opacity: f64,
        #[serde(default = "default_box_padding")]
        box_padding: f64,
        #[serde(default)]
        is_subtitle: bool,
    },
    Counter {
        start: f64,
        end: f64,
        positions: Vec<Position>,
        from: f64,
        to: f64,
        decimals: usize,
        #[serde(default)]
        template: String,
        #[serde(default = "default_easing")]
        easing: String,
        size: f64,
        color: String,
        family: String,
        weight: u16,
        anchor: String,
        animation: String,
    },
    Shape {
        start: f64,
        end: f64,
        #[serde(default = "default_rect")]
        kind: String,
        positions: Vec<Position>,
        width: f64,
        height: f64,
        color: String,
        stroke: bool,
        #[serde(default = "default_stroke_w")]
        stroke_width: usize,
        #[serde(default)]
        radius: f64,
        #[serde(default = "default_none")]
        animation: String,
        #[serde(default = "default_easing")]
        easing: String,
    },
    Image {
        start: f64,
        end: f64,
        src: String,
        positions: Vec<Position>,
        width: f64,
        height: f64,
        #[serde(default = "default_cover")]
        fit: String,
        #[serde(default = "default_one")]
        zoom: f64,
        #[serde(default = "default_none")]
        animation: String,
        #[serde(default = "default_easing")]
        easing: String,
    },
    Video {
        start: f64,
        end: f64,
        src: String,
        positions: Vec<Position>,
        width: f64,
        height: f64,
        #[serde(default = "default_cover")]
        fit: String,
        #[serde(default)]
        offset: f64,
        #[serde(default)]
        looping: bool,
        #[serde(default = "default_none")]
        animation: String,
        #[serde(default = "default_easing")]
        easing: String,
    },
    Waveform {
        start: f64,
        end: f64,
        src: String,
        x: f64,
        y: f64,
        width: f64,
        height: f64,
        color: String,
    },
}

fn default_one() -> f64 {
    1.0
}
fn default_easing() -> String {
    "linear".to_string()
}
fn default_rect() -> String {
    "rect".to_string()
}
fn default_none() -> String {
    "none".to_string()
}
fn default_cover() -> String {
    "cover".to_string()
}
fn default_box_opacity() -> f64 {
    0.72
}
fn default_box_padding() -> f64 {
    13.0
}
fn default_stroke_w() -> usize {
    3
}

#[derive(Debug, Deserialize)]
struct Position {
    time: f64,
    x: f64,
    y: f64,
    opacity: f64,
    #[serde(default = "default_one")]
    scale: f64,
    #[serde(default)]
    easing: Option<String>,
}

fn apply_easing(p: f64, easing: &str) -> f64 {
    let t = p.clamp(0.0, 1.0);
    match easing {
        "easeIn" => t * t,
        "easeOut" => 1.0 - (1.0 - t) * (1.0 - t),
        "easeInOut" => {
            if t < 0.5 {
                2.0 * t * t
            } else {
                1.0 - 2.0 * (1.0 - t) * (1.0 - t)
            }
        }
        _ => t,
    }
}

fn position_at(positions: &[Position], time: f64, default_easing: &str) -> (f64, f64, f64, f64) {
    for pair in positions.windows(2) {
        let [before, after] = pair else { unreachable!() };
        if time <= after.time {
            let span = (after.time - before.time).max(1e-9);
            let raw = ((time - before.time) / span).clamp(0.0, 1.0);
            let ease = after.easing.as_deref().unwrap_or(default_easing);
            let mix = apply_easing(raw, ease);
            return (
                before.x + (after.x - before.x) * mix,
                before.y + (after.y - before.y) * mix,
                before.opacity + (after.opacity - before.opacity) * mix,
                before.scale + (after.scale - before.scale) * mix,
            );
        }
    }
    positions
        .last()
        .map_or((0.0, 0.0, 1.0, 1.0), |last| (last.x, last.y, last.opacity, last.scale))
}

fn preserve_aspect(fit: &str) -> &'static str {
    match fit {
        "contain" => "xMidYMid meet",
        "stretch" => "none",
        _ => "xMidYMid slice",
    }
}

struct Movie<const W: usize, const H: usize, const FPS: usize>(Storyboard);

impl<const W: usize, const H: usize, const FPS: usize> Video for Movie<W, H, FPS> {
    const WIDTH: usize = W;
    const HEIGHT: usize = H;
    const FPS: usize = FPS;

    fn duration(&self) -> Duration<'_> {
        Duration::Frames(self.0.frames)
    }

    fn audio(&self) -> AudioMap<'_> {
        if self.0.audio.is_empty() {
            return AudioMap::none();
        }
        let tracks = self
            .0
            .audio
            .iter()
            .map(|cue| {
                let mut tr = AudioTrack::new(
                    cue.src.as_str(),
                    AudioTimestamp::Second(cue.start as f32)..AudioTimestamp::Second(cue.end as f32),
                )
                .volume(cue.volume as f32)
                .offset(cue.offset as f32)
                .fade_in(cue.fade_in as f32)
                .fade_out(cue.fade_out as f32);
                if cue.role == "voice" {
                    tr = tr.voice();
                } else if self.0.audio_ducking && cue.role == "music" {
                    tr = tr.duck_under_voice();
                }
                tr
            })
            .collect::<Vec<_>>();
        AudioMap::from(tracks)
    }

    fn render_frame<'a>(&'a self, frame: Frame, ctx: &FFramesContext<'a, '_>) -> Svgr<'a> {
        let Some(scene) = self.0.scenes.iter().find(|scene| frame.index < scene.end) else {
            return fframes::svgr!(<svg xmlns="http://www.w3.org/2000/svg" width={W} height={H}/>);
        };
        let w = W as f64;
        let h = H as f64;
        let actual_fps = frame.fps.max(1) as f64;
        let frame_in_scene = frame.index.saturating_sub(scene.first);
        let time = frame_in_scene as f64 / actual_fps;
        let mut draw: Vec<Svgr<'a>> = vec![];

        for layer in &scene.layers {
            match layer {
                Layer::Shape {
                    start,
                    end,
                    kind,
                    positions,
                    width,
                    height,
                    color,
                    stroke,
                    stroke_width,
                    radius,
                    animation,
                    easing,
                } if time >= *start && time < *end => {
                    let elapsed = time - start;
                    let (mut x, mut y, mut opacity, scale) = position_at(positions, elapsed, easing);
                    if animation != "none" {
                        let remaining = (1.0 - (elapsed / 0.55).clamp(0.0, 1.0)).powi(2);
                        opacity *= 1.0 - remaining;
                        if animation == "rise" {
                            y += 0.045 * remaining;
                        }
                        if animation == "slideLeft" {
                            x += 0.07 * remaining;
                        }
                    }
                    let (fill, outline) = if *stroke {
                        ("none", color.as_str())
                    } else {
                        (color.as_str(), "none")
                    };
                    let sw = (*stroke_width).max(1);
                    let pw = width * w * scale;
                    let ph = height * h * scale;
                    if kind == "circle" {
                        draw.push(fframes::svgr!(
                            <ellipse cx={x * w + pw / 2.0} cy={y * h + ph / 2.0} rx={pw / 2.0} ry={ph / 2.0}
                                     fill={fill} stroke={outline} stroke-width={sw} opacity={opacity}/>
                        ));
                    } else {
                        let rx = (*radius) * pw.min(ph);
                        draw.push(fframes::svgr!(
                            <rect x={x * w} y={y * h} width={pw} height={ph} rx={rx} ry={rx}
                                  fill={fill} stroke={outline} stroke-width={sw} opacity={opacity}/>
                        ));
                    }
                }
                Layer::Image {
                    start,
                    end,
                    src,
                    positions,
                    width,
                    height,
                    fit,
                    zoom,
                    animation,
                    easing,
                } if time >= *start && time < *end => {
                    if let Some(img) = ctx.get_image(src.as_str()) {
                        let elapsed = time - start;
                        let dur = (end - start).max(1e-6);
                        let (mut x, mut y, mut opacity, scale) = position_at(positions, elapsed, easing);
                        if animation != "none" {
                            let remaining = (1.0 - (elapsed / 0.55).clamp(0.0, 1.0)).powi(2);
                            opacity *= 1.0 - remaining;
                            if animation == "rise" {
                                y += 0.045 * remaining;
                            }
                            if animation == "slideLeft" {
                                x += 0.07 * remaining;
                            }
                        }
                        let pw = width * w * scale;
                        let ph = height * h * scale;
                        let px = x * w;
                        let py = y * h;
                        let par = preserve_aspect(fit);
                        if (*zoom - 1.0).abs() > 1e-4 {
                            let progress = (elapsed / dur).clamp(0.0, 1.0);
                            let z = if *zoom > 1.0 {
                                1.0 + (*zoom - 1.0) * progress
                            } else {
                                let start_z = 1.0 / (*zoom).max(0.5);
                                start_z - (start_z - 1.0) * progress
                            };
                            let ix = (1.0 - z) * pw / 2.0;
                            let iy = (1.0 - z) * ph / 2.0;
                            draw.push(fframes::svgr!(
                                <svg x={px} y={py} width={pw} height={ph} opacity={opacity}>
                                    <image href={img.href()} x={ix} y={iy} width={pw * z} height={ph * z}
                                           preserveAspectRatio={par}/>
                                </svg>
                            ));
                        } else {
                            draw.push(fframes::svgr!(
                                <image href={img.href()} x={px} y={py} width={pw} height={ph}
                                       preserveAspectRatio={par} opacity={opacity}/>
                            ));
                        }
                    }
                }
                Layer::Video {
                    start,
                    end,
                    src,
                    positions,
                    width,
                    height,
                    fit,
                    offset: _,
                    looping,
                    animation,
                    easing,
                } if time >= *start && time < *end => {
                    let scene_frame = Frame::clone_with_scene_offset(&frame, scene.first);
                    let video_frame = scene_frame.get_synced_video_frame(
                        ctx,
                        src.as_str(),
                        &SyncVideoFrameInput {
                            start_from: *start as f32,
                            looping: *looping,
                            editor_fallback_image: None,
                        },
                    );
                    if let Some(vf) = video_frame {
                        let img = vf.into_image();
                        let elapsed = time - start;
                        let (mut x, mut y, mut opacity, scale) = position_at(positions, elapsed, easing);
                        if animation != "none" {
                            let remaining = (1.0 - (elapsed / 0.55).clamp(0.0, 1.0)).powi(2);
                            opacity *= 1.0 - remaining;
                            if animation == "rise" {
                                y += 0.045 * remaining;
                            }
                            if animation == "slideLeft" {
                                x += 0.07 * remaining;
                            }
                        }
                        let pw = width * w * scale;
                        let ph = height * h * scale;
                        let par = preserve_aspect(fit);
                        draw.push(fframes::svgr!(
                            <image href={img.href()} x={x * w} y={y * h} width={pw} height={ph}
                                   preserveAspectRatio={par} opacity={opacity}/>
                        ));
                    }
                }
                Layer::Waveform {
                    start,
                    end,
                    src,
                    x,
                    y,
                    width,
                    height,
                    color,
                } if time >= *start && time < *end => {
                    if let Some(audio) = ctx.get_audio(src.as_str()) {
                        let samples = frame.visualize_audio_frame(VisualizeFrameInput {
                            audio,
                            sample_size: SampleSize::S64,
                            smooth_level: 2,
                            window: None,
                        });
                        let pw = width * w;
                        let ph = height * h;
                        let px = x * w;
                        let py = y * h;
                        let count = samples.len().max(1);
                        let bar_w = (pw / count as f64).max(2.0);
                        let gap = (bar_w * 0.25).min(3.0);
                        let mid_y = py + ph / 2.0;
                        let bars = samples
                            .iter()
                            .enumerate()
                            .map(|(i, val)| {
                                let amp = (val.abs() as f64).min(1.0);
                                let bh = (amp * ph).max(2.0);
                                let bx = px + i as f64 * bar_w;
                                fframes::svgr!(
                                    <rect x={bx} y={mid_y - bh / 2.0} width={(bar_w - gap).max(1.0)}
                                          height={bh} rx="1" fill={color.as_str()}/>
                                )
                            })
                            .collect::<Vec<_>>();
                        draw.push(fframes::svgr!(<g>{bars}</g>));
                    }
                }
                Layer::Counter {
                    start,
                    end,
                    positions,
                    from,
                    to,
                    decimals,
                    template,
                    easing,
                    size,
                    color,
                    family,
                    weight,
                    anchor,
                    animation,
                } if time >= *start && time < *end => {
                    let elapsed = time - start;
                    let dur = (end - start).max(1e-6);
                    let (mut x, mut y, mut opacity, scale) = position_at(positions, elapsed, "linear");
                    if animation != "none" {
                        let remaining = (1.0 - (elapsed / 0.55).clamp(0.0, 1.0)).powi(2);
                        opacity *= 1.0 - remaining;
                        if animation == "rise" {
                            y += 0.045 * remaining;
                        }
                        if animation == "slideLeft" {
                            x += 0.07 * remaining;
                        }
                    }
                    let progress = apply_easing((elapsed / dur).clamp(0.0, 1.0), easing);
                    let val = from + (to - from) * progress;
                    let formatted_val = if *decimals == 0 {
                        format!("{}", val.trunc() as i64)
                    } else {
                        format!("{:.*}", *decimals, val)
                    };
                    let text_out = if template.contains("{value}") {
                        template.replace("{value}", &formatted_val)
                    } else {
                        formatted_val
                    };
                    let px_size = (size * w.min(h) * scale).max(10.0);
                    draw.push(fframes::svgr!(
                        <text x={x * w} y={y * h + px_size * 0.81}
                              font-family={family.as_str()} font-weight={*weight} font-size={px_size}
                              text-anchor={anchor.as_str()} opacity={opacity} fill={color.as_str()}>{text_out}</text>
                    ));
                }
                Layer::Text {
                    start,
                    end,
                    positions,
                    content,
                    size,
                    color,
                    family,
                    weight,
                    anchor,
                    animation,
                    easing,
                    box_color,
                    box_opacity,
                    box_padding,
                    is_subtitle,
                } if time >= *start && time < *end => {
                    let elapsed = time - start;
                    let (mut x, mut y, mut opacity, scale) = position_at(positions, elapsed, easing);
                    if animation != "none" {
                        let remaining = (1.0 - (elapsed / 0.55).clamp(0.0, 1.0)).powi(2);
                        opacity *= 1.0 - remaining;
                        if animation == "rise" {
                            y += 0.045 * remaining;
                        }
                        if animation == "slideLeft" {
                            x += 0.07 * remaining;
                        }
                    }
                    let px_size = (size * w.min(h) * scale).max(10.0);
                    let lines: Vec<&str> = content.lines().collect();
                    if *is_subtitle || box_color.is_some() {
                        let max_chars = lines.iter().map(|l| l.chars().count()).max().unwrap_or(1) as f64;
                        let est_w = max_chars * px_size * 0.54 + box_padding * 2.0;
                        let est_h = (lines.len().max(1) as f64) * (px_size * 1.18) + box_padding * 1.4;
                        let bx = match anchor.as_str() {
                            "middle" => x * w - est_w / 2.0,
                            "end" => x * w - est_w,
                            _ => x * w - box_padding,
                        };
                        let by = y * h - box_padding * 0.6;
                        let bg = box_color.as_deref().unwrap_or("#000000");
                        draw.push(fframes::svgr!(
                            <rect x={bx} y={by} width={est_w} height={est_h} rx="6"
                                  fill={bg} opacity={opacity * box_opacity}/>
                        ));
                    }
                    for (index, line) in lines.iter().enumerate() {
                        draw.push(fframes::svgr!(
                            <text x={x * w} y={y * h + px_size * (0.81 + index as f64 * 1.18)}
                                  font-family={family.as_str()} font-weight={*weight} font-size={px_size}
                                  text-anchor={anchor.as_str()} opacity={opacity} fill={color.as_str()}>{*line}</text>
                        ));
                    }
                }
                _ => {}
            }
        }

        let fade = if scene.fade_frames > 0 {
            let remaining = scene.end.saturating_sub(1).saturating_sub(frame.index);
            1.0 - (remaining.min(frame_in_scene) as f64 / scene.fade_frames as f64).min(1.0)
        } else {
            0.0
        };
        fframes::svgr!(
            <svg xmlns="http://www.w3.org/2000/svg" width={W} height={H}>
                <rect width={W} height={H} fill={scene.background.as_str()}/>
                {draw}
                <rect width={W} height={H} fill="#000000" opacity={fade}/>
            </svg>
        )
    }
}

fn build_media_provider(manifest: &MediaManifest) -> Result<DynamicMediaProvider<'static>, Box<dyn Error>> {
    let mut provider = DynamicMediaProvider::default();
    for (key, abs_path) in &manifest.images {
        let bytes = fs::read(abs_path)?;
        let leaked: &'static [u8] = Box::leak(bytes.into_boxed_slice());
        let img = ImageData::new_from_bytes(key, leaked).map_err(|e| format!("{e:?}"))?;
        provider = provider.with_image(key.clone(), img);
    }
    for (key, abs_path) in &manifest.audio {
        let decoded = PreloadedAudioData::decode_raw_file_stereo(None, &PathBuf::from(abs_path))
            .map_err(|e| format!("{e:?}"))?;
        provider = provider.with_audio(key.clone(), AudioData::Preloaded(decoded));
    }
    for (key, abs_path) in &manifest.videos {
        provider = provider.with_video(
            key.clone(),
            VideoMedia {
                path: PathBuf::from(abs_path),
                metadata: None,
            },
        );
    }
    for font in &manifest.fonts {
        let bytes = fs::read(&font.path)?;
        provider = provider.with_font(RawFontData {
            file_name: font.name.clone(),
            data: Arc::new(bytes),
        });
    }
    Ok(provider)
}

fn render<const W: usize, const H: usize, const FPS: usize>(
    project: Storyboard,
    backend: &str,
    destination: &Path,
    scale_resolution: f64,
    override_fps: Option<usize>,
) -> Result<(), Box<dyn Error>> {
    let media = build_media_provider(&project.media)?;
    let movie = Movie::<W, H, FPS>(project);
    let quality = movie.0.quality.clamp(16, 36).to_string();
    let software_h264 = [("crf", quality.as_str()), ("preset", "veryfast"), ("threads", "4")];
    let software_h265 = [("crf", quality.as_str()), ("preset", "veryfast"), ("x265-params", "log-level=error")];
    let quick_sync = [("global_quality", quality.as_str()), ("preset", "fast")];

    let (preferred, params, pixel_format) = match (movie.0.codec.as_str(), movie.0.encoder.as_str()) {
        ("h264", "software") => ("libx264", software_h264.as_slice(), AV_PIX_FMT_YUV420P),
        ("h265", "software") => ("libx265", software_h265.as_slice(), AV_PIX_FMT_YUV420P),
        ("h264", "qsv") => ("h264_qsv", quick_sync.as_slice(), AV_PIX_FMT_NV12),
        ("h265", "qsv") => ("hevc_qsv", quick_sync.as_slice(), AV_PIX_FMT_NV12),
        _ => return Err("Unknown native codec/encoder".into()),
    };

    let staging = destination.with_extension("chunks");
    let effective_fps = override_fps.unwrap_or(FPS);
    let options = RenderOptions {
        media: Some(&media),
        load_system_fonts: true,
        override_fps,
        scale_resolution,
        tmp_files_directory: Some(&staging),
        logger: FFramesLoggerVariant::Json,
        audio_mix: AudioMixOptions {
            limiter: Some(LimiterOptions::default()),
            ..Default::default()
        },
        video_encoder_options: EncoderOptions {
            preferred_encoder: Some(preferred),
            codec_params: Some(params),
            pixel_format,
            gop_size: (effective_fps * 2) as i32,
            ..Default::default()
        },
        ..Default::default()
    };

    match backend {
        "fframes-cpu" => fframes::render(
            destination,
            &movie,
            fframes::cpu::CpuRenderingBackend {
                concurrency: 4,
                ..Default::default()
            },
            &options,
        )?,
        "fframes-gpu" => {
            let target_w = (((W as f64 * scale_resolution) / 2.0).round() as usize * 2).max(2);
            let target_h = (((H as f64 * scale_resolution) / 2.0).round() as usize * 2).max(2);
            let gpu = SkiaVulkanCtx::new(target_w, target_h)?;
            let config = SkiaPipelineConfig {
                encoder_threads: 4,
                ..Default::default()
            };
            fframes::render(destination, &movie, SkiaFFramesRenderer::new(config, &gpu), &options)?;
        }
        _ => return Err("Unknown native backend".into()),
    }
    Ok(())
}

fn even(n: usize) -> usize {
    (n / 2) * 2
}

fn matches_aspect(w: usize, h: usize, bw: usize, bh: usize) -> Option<f64> {
    let scale = w as f64 / bw as f64;
    let sw = (((bw as f64 * scale) / 2.0).round() as usize * 2).max(2);
    let sh = (((bh as f64 * scale) / 2.0).round() as usize * 2).max(2);
    if sw == even(w) && sh == even(h) {
        Some(scale)
    } else {
        None
    }
}

fn main() -> Result<(), Box<dyn Error>> {
    let arguments: Vec<_> = std::env::args_os().skip(1).collect();
    let [backend, input, output] = arguments.as_slice() else {
        return Err("Usage: arkus-native-renderer <fframes-cpu|fframes-gpu> <internal-json> <output>".into());
    };
    let backend = backend.to_str().ok_or("Invalid backend")?;
    let project: Storyboard = serde_json::from_reader(File::open(input)?)?;
    let output = Path::new(output);
    let w = project.width;
    let h = project.height;
    let fps = project.fps;

    if let Some(scale) = matches_aspect(w, h, 1920, 1080) {
        render::<1920, 1080, 30>(project, backend, output, scale, (fps != 30).then_some(fps))
    } else if let Some(scale) = matches_aspect(w, h, 1080, 1920) {
        render::<1080, 1920, 30>(project, backend, output, scale, (fps != 30).then_some(fps))
    } else if let Some(scale) = matches_aspect(w, h, 1080, 1080) {
        render::<1080, 1080, 30>(project, backend, output, scale, (fps != 30).then_some(fps))
    } else if let Some(scale) = matches_aspect(w, h, 1440, 1080) {
        render::<1440, 1080, 30>(project, backend, output, scale, (fps != 30).then_some(fps))
    } else if let Some(scale) = matches_aspect(w, h, 1080, 1350) {
        render::<1080, 1350, 30>(project, backend, output, scale, (fps != 30).then_some(fps))
    } else {
        Err("Native mode supports 16:9, 9:16, 1:1, 4:3, and 4:5 aspect ratios".into())
    }
}
