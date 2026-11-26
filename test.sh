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

# Run the image, check the exit code, that the output file exists and (optionally) contains a text
# Usage: run_test <name> <expected exit code> <output file or ""> <text in output or ""> <arguments...>
run_test() {
    local name="$1" expected_exit="$2" output="$3" expected_text="$4"
    shift 4
    info "$name"
    docker run --rm $PLATFORM -v $(pwd):/data -w /data $DOCKER_IMAGE "$@" > /dev/null 2>&1
    local exit_code=$?
    if [ $exit_code -ne $expected_exit ]; then
        error "$name: exit code $exit_code, expected $expected_exit"
        EXIT_STATUS=1
    elif [ -n "$output" ] && [ ! -s "$output" ]; then
        error "$name: $output not saved"
        EXIT_STATUS=1
    elif [ -n "$expected_text" ] && ! grep -q "$expected_text" "$output"; then
        error "$name: $output does not contain $expected_text"
        EXIT_STATUS=1
    else
        success "passed"
    fi
}

T=$TEMPORARY_DIRECTORY
KEY="--openai-key $OPENAI_API_KEY"

run_test "Test #01: Show help" 0 "" "" --help
run_test "Test #02: Extract config" 0 "$T/config.json" "pdfix_generate_formula_mathml_openai" config -o $T/config.json
run_test "Test #03: Alt text pdf->pdf" 0 "$T/air_quality-alt-text.pdf" "" generate-alt-text $KEY -i example/air_quality-tagged.pdf -o $T/air_quality-alt-text.pdf --overwrite true --params example/params_alt_text.json
run_test "Test #04: Alt text img->txt" 0 "$T/image_example.txt" "" generate-alt-text $KEY -i example/image_example.jpg -o $T/image_example.txt
run_test "Test #05: MathML pdf->pdf" 0 "$T/formula_example-mathml.pdf" "mathml-4.xml" generate-mathml $KEY -i example/formula_example-tagged.pdf -o $T/formula_example-mathml.pdf --params example/params_mathml.json
run_test "Test #06: MathML img->xml" 0 "$T/formula_example.xml" "<math xmlns=" generate-mathml $KEY -i example/formula_example.jpg -o $T/formula_example.xml
run_test "Test #07: Alt text xml->txt" 0 "$T/formula_example.txt" "" generate-alt-text $KEY -i $T/formula_example.xml -o $T/formula_example.txt
run_test "Test #08: Table summary pdf->pdf" 0 "$T/food_fact_sheet-table.pdf" "" generate-table-summary $KEY -i example/food_fact_sheet-tagged.pdf -o $T/food_fact_sheet-table.pdf --overwrite true --params example/params_table.json
run_test "Test #09: Table summary img->txt" 0 "$T/table_example.txt" "" generate-table-summary $KEY -i example/table_example.jpg -o $T/table_example.txt
run_test "Test #10: Not allowed output extension" 17 "" "" generate-mathml $KEY -i example/formula_example.jpg -o $T/formula_example.txt
run_test "Test #11: Input is not a PDF" 14 "" "" generate-alt-text $KEY -i example/image_example.jpg -o $T/image_example.pdf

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
