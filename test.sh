#!/bin/bash

# This is local docker test during build and push action.

# Colors for output into console
GREEN='\033[0;32m'
RED='\033[0;31m'
PURPLE='\033[0;35m'
NC='\033[0m' # No Color

# Function to print info messages
info() { echo -e "${PURPLE}$1${NC}"; }

# Function to print success messages
success() { echo -e "${GREEN}$1${NC}"; }

# Function to print error messages
error() { echo -e "${RED}ERROR: $1${NC}"; }

# Check if the required arguments are provided
if [ "$#" -ne 1 ]; then
    error "Usage: $0 <OPENAI_API_KEY>"
    exit 1
fi

# init
pushd "$(dirname $0)" > /dev/null

EXIT_STATUS=0
DOCKER_IMAGE="pdf-accessibility-openai:test"
PLATFORM="--platform linux/amd64"
TEMPORARY_DIRECTORY=".test"
OPENAI_API_KEY=$1

info "Building docker image..."
docker build $PLATFORM -t $DOCKER_IMAGE .

if [ -d "$(pwd)/$TEMPORARY_DIRECTORY" ]; then
    rm -rf $(pwd)/$TEMPORARY_DIRECTORY
fi
mkdir -p $(pwd)/$TEMPORARY_DIRECTORY

info "List files in /usr/alt-text-openai"
docker run --rm $PLATFORM -v $(pwd):/data -w /data --entrypoint ls $DOCKER_IMAGE /usr/alt-text-openai/

# Run the image and check that the output file was saved
# Usage: run_test <name> <output file or ""> <arguments...>
run_test() {
    local name="$1" output="$2"
    shift 2
    info "$name"
    docker run --rm $PLATFORM -v $(pwd):/data -w /data $DOCKER_IMAGE "$@" > /dev/null
    local exit_code=$?
    if [ -z "$output" ] && [ $exit_code -eq 0 ]; then
        success "passed"
    elif [ -n "$output" ] && [ -f "$output" ]; then
        success "passed"
    else
        error "$name failed"
        EXIT_STATUS=1
    fi
}

T=$TEMPORARY_DIRECTORY
KEY="--openai-key $OPENAI_API_KEY"

run_test "Test #01: Show help" "" --help
run_test "Test #02: Extract config" "$T/config.json" config -o $T/config.json
run_test "Test #03: Alt text pdf->pdf" "$T/air_quality-alt-text.pdf" generate-alt-text $KEY -i examples/air_quality-tagged.pdf -o $T/air_quality-alt-text.pdf --overwrite true --params examples/params_alt_text.json
run_test "Test #04: Alt text img->txt" "$T/image_example.txt" generate-alt-text $KEY -i examples/image_example.jpg -o $T/image_example.txt
run_test "Test #05: MathML pdf->pdf" "$T/formula_example-mathml.pdf" generate-mathml $KEY -i examples/formula_example-tagged.pdf -o $T/formula_example-mathml.pdf --params examples/params_mathml.json
run_test "Test #06: MathML img->xml" "$T/formula_example.xml" generate-mathml $KEY -i examples/formula_example.jpg -o $T/formula_example.xml
run_test "Test #07: Alt text xml->txt" "$T/formula_example.txt" generate-alt-text $KEY -i $T/formula_example.xml -o $T/formula_example.txt
run_test "Test #08: Table summary pdf->pdf" "$T/food_fact_sheet-table.pdf" generate-table-summary $KEY -i examples/food_fact_sheet-tagged.pdf -o $T/food_fact_sheet-table.pdf --overwrite true --params examples/params_table.json
run_test "Test #09: Table summary img->txt" "$T/table_example.txt" generate-table-summary $KEY -i examples/table_example.jpg -o $T/table_example.txt

info "Cleaning up temporary files from tests"
rm -rf $(pwd)/$TEMPORARY_DIRECTORY

info "Removing testing docker image"
docker rmi $DOCKER_IMAGE

popd > /dev/null

if [ $EXIT_STATUS -eq 1 ]; then
    error "One or more tests failed."
    exit 1
else
    success "All tests passed."
    exit 0
fi
