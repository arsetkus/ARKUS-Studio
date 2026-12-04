@echo off
setlocal
cd /d "%~dp0.."
set "CARGO_HOME=%CD%\.runtime\cargo"
set "RUSTUP_HOME=%CD%\.runtime\rustup"
if not defined CARGO_TARGET_DIR set "CARGO_TARGET_DIR=%CD%\.runtime\fframes-target"
if not defined FFMPEG_DIR set "FFMPEG_DIR=%CD%\.runtime\sdk\ffmpeg\ffmpeg-9.0-full_build-shared"
if not defined LIBCLANG_PATH set "LIBCLANG_PATH=%CD%\.runtime\sdk\llvm"
if not defined ARKUS_VCVARS set "ARKUS_VCVARS=%CD%\.runtime\vs\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%ARKUS_VCVARS%" (
    echo Cannot find Visual C++ vcvars64.bat.
    exit /b 2
)
if not exist "%FFMPEG_DIR%\lib\avcodec.lib" (
    echo Cannot find the FFmpeg 9 import libraries.
    exit /b 2
)
if not exist "%LIBCLANG_PATH%\libclang.dll" (
    echo Cannot find libclang.dll.
    exit /b 2
)
call "%ARKUS_VCVARS%" || exit /b 2
set "PATH=%CARGO_HOME%\bin;%FFMPEG_DIR%\bin;%PATH%"
set "CARGO_INCREMENTAL=0"
set "CARGO_PROFILE_DEV_DEBUG=0"
set "CARGO_PROFILE_TEST_DEBUG=0"
if "%~1"=="" (
    cargo test --manifest-path upstream\Cargo.toml --locked --offline -j 2 -p e2e-tests --test render_smoke -- --nocapture
) else (
    cargo %*
)
exit /b %ERRORLEVEL%
