#!/bin/sh
set -eu

PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TEMPLATE_DIR="$PROJECT_ROOT/packaging/debian"
PACKAGE_VERSION="0.10.0~dev1"
PACKAGE_NAME="linux-service-center"
OUTPUT_DIR="$PROJECT_ROOT/dist"

for command_name in dpkg-buildpackage dpkg-checkbuilddeps dpkg-deb dh; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        echo "Missing Debian build tool: $command_name" >&2
        echo "Install build dependencies first, for example:" >&2
        echo "  sudo apt install build-essential debhelper dpkg-dev git python3-tk python3-pil python3-pil.imagetk" >&2
        exit 2
    fi
done

WORK_DIR=$(mktemp -d -t linux-service-center-deb.XXXXXX)
SOURCE_DIR="$WORK_DIR/linux-service-center-0.10.0"

cleanup() {
    rm -rf "$WORK_DIR"
}
trap cleanup EXIT HUP INT TERM

mkdir -p "$SOURCE_DIR/debian/source"

copy_python_tree() {
    source_dir=$1
    destination_dir=$2
    mkdir -p "$destination_dir"

    find "$source_dir" -type f -name '*.py' -print | while IFS= read -r source_file; do
        relative_path=${source_file#"$source_dir/"}
        destination_file="$destination_dir/$relative_path"
        mkdir -p "$(dirname "$destination_file")"
        cp "$source_file" "$destination_file"
    done
}

for directory in assistant backends cli core diagnostics models ui tests; do
    copy_python_tree "$PROJECT_ROOT/$directory" "$SOURCE_DIR/$directory"
done

mkdir -p "$SOURCE_DIR/scripts" "$SOURCE_DIR/packaging/debian"
for file in release_gate.py build_deb.sh; do
    cp "$PROJECT_ROOT/scripts/$file" "$SOURCE_DIR/scripts/$file"
done

for file in \
    changelog.txt \
    cli-launcher.sh \
    control.txt \
    copyright.txt \
    desktop-entry.txt \
    docs.txt \
    gui-launcher.sh \
    install.txt \
    README.Debian.md \
    rules.txt \
    source-format.txt
do
    cp "$TEMPLATE_DIR/$file" "$SOURCE_DIR/packaging/debian/$file"
done

for file in README.md CHANGELOG.md LICENSE.txt requirements.txt logo.PNG; do
    cp "$PROJECT_ROOT/$file" "$SOURCE_DIR/"
done

if find "$SOURCE_DIR" -type f \( -name '*.pyc' -o -name '*.pyo' \) -print | grep -q .; then
    echo "Refusing to build: staged source contains Python bytecode." >&2
    exit 4
fi
if find "$SOURCE_DIR" -type d -name '__pycache__' -print | grep -q .; then
    echo "Refusing to build: staged source contains __pycache__." >&2
    exit 4
fi

cp "$TEMPLATE_DIR/control.txt" "$SOURCE_DIR/debian/control"
cp "$TEMPLATE_DIR/changelog.txt" "$SOURCE_DIR/debian/changelog"
cp "$TEMPLATE_DIR/rules.txt" "$SOURCE_DIR/debian/rules"
cp "$TEMPLATE_DIR/install.txt" "$SOURCE_DIR/debian/install"
cp "$TEMPLATE_DIR/docs.txt" "$SOURCE_DIR/debian/docs"
cp "$TEMPLATE_DIR/copyright.txt" "$SOURCE_DIR/debian/copyright"
cp "$TEMPLATE_DIR/source-format.txt" "$SOURCE_DIR/debian/source/format"
cp "$TEMPLATE_DIR/README.Debian.md" "$SOURCE_DIR/debian/README.Debian"
cp "$TEMPLATE_DIR/gui-launcher.sh" "$SOURCE_DIR/debian/linux-service-center-launcher"
cp "$TEMPLATE_DIR/cli-launcher.sh" "$SOURCE_DIR/debian/linux-service-center-cli-launcher"
cp "$TEMPLATE_DIR/desktop-entry.txt" "$SOURCE_DIR/debian/linux-service-center.desktop"

chmod 0755 \
    "$SOURCE_DIR/debian/rules" \
    "$SOURCE_DIR/debian/linux-service-center-launcher" \
    "$SOURCE_DIR/debian/linux-service-center-cli-launcher"

cd "$SOURCE_DIR"

echo "==> Checking Debian build dependencies"
dpkg-checkbuilddeps

echo "==> Building $PACKAGE_NAME $PACKAGE_VERSION in isolated source tree"
dpkg-buildpackage -b -us -uc

DEB_PATH="$WORK_DIR/${PACKAGE_NAME}_${PACKAGE_VERSION}_all.deb"
if [ ! -f "$DEB_PATH" ]; then
    echo "Expected package was not produced: $DEB_PATH" >&2
    exit 3
fi

mkdir -p "$OUTPUT_DIR"
cp "$DEB_PATH" "$OUTPUT_DIR/"

FINAL_DEB="$OUTPUT_DIR/$(basename "$DEB_PATH")"

echo
echo "==> Package metadata"
dpkg-deb --info "$FINAL_DEB"

echo
echo "==> Runtime payload"
dpkg-deb --contents "$FINAL_DEB"

if command -v lintian >/dev/null 2>&1; then
    echo
    echo "==> Lintian"
    lintian "$FINAL_DEB" || true
fi

echo
echo "Built successfully:"
echo "  $FINAL_DEB"
