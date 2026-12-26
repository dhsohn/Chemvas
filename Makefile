.PHONY: check check-native test

# The selector reaches the recipe through the environment, unexpanded, so
# neither make nor the shell ever evaluates its contents.
export CHEMVAS_TEST_SELECTOR := $(value TEST)
unexport TEST

check:
	bash scripts/check.sh

check-native:
	bash scripts/check.sh --native-smoke

test:
	bash scripts/check.sh --test-only "$$CHEMVAS_TEST_SELECTOR"
