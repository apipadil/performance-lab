"""Create a portable ZIP containing only reviewed source and bundled fictional assets."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    'app.py', 'README.md', 'requirements.txt', 'requirements-dev.txt', 'sample.csv', '.gitignore',
    '.streamlit/config.toml', 'styles/lab.css', 'docs/AUDIT.md', 'docs/VALIDATION.md', 'docs/VIDEO_PIPELINE.md',
    'core/catalog.py', 'core/data.py', 'core/statistics.py',
    'reports/model.py', 'reports/exporters.py', 'reports/typography.py', 'reports/video.py',
    'video_studio/__init__.py', 'video_studio/blender_scene.py', 'video_studio/design_bridge.py',
    'ui/common.py', 'ui/analytics.py', 'ui/operations.py', 'ui/admin.py',
    'tests/browser_qa.py', 'tests/test_application.py', 'tests/test_analytics_views.py', 'tests/test_data.py',
    'tests/test_exports.py', 'tests/test_statistics.py', 'tests/test_advanced_analytics.py', 'tests/test_video_studio.py',
    'scripts/package_release.py', 'scripts/render_video.py',
    'static/Inter-latin.woff2', 'static/Inter-Regular.otf', 'static/Inter-Bold.otf',
    'static/Inter-LICENSE.txt', 'static/Lucide-LICENSE.txt',
    'static/layout-dashboard.svg', 'static/users.svg', 'static/clipboard-list.svg',
    'static/chart-no-axes-combined.svg', 'static/network.svg', 'static/files.svg', 'static/database.svg',
    'static/settings.svg', 'static/info.svg',
    'demo_exports/sample-athlete-report.docx', 'demo_exports/sample-athlete-report.pdf',
    'demo_exports/sample-athlete-report.pptx', 'demo_exports/sample-athlete-report.xlsx',
)


def package(destination: Path):
    if not all((ROOT / name).is_file() and not (ROOT / name).is_symlink() for name in FILES):
        raise ValueError('A required release file is missing or is a symlink.')
    archive_paths = [f'Performance-Lab/{name}' for name in FILES]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, mode='x', compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for name, path in zip(FILES, archive_paths):
            archive.write(ROOT / name, arcname=path)
    with ZipFile(destination) as archive:
        if archive.testzip() or archive.namelist() != archive_paths:
            raise ValueError('Archive integrity check failed.')
        if any(archive.read(path) != (ROOT / name).read_bytes() for name, path in zip(FILES, archive_paths)):
            raise ValueError('Archive does not match reviewed source bytes.')
    print(f'{destination.resolve()} — {len(FILES)} files verified')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    package(parser.parse_args().destination)
