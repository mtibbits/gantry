#!/usr/bin/env bats
# A made-up suite, recorded for tests/fixtures/verification/bats_suffix.xml (#71).
# bats writes no testcase properties, so each link is a [verifies: ...] name suffix.

@test "the lamp is lit [verifies: lighthouse:FR-1]" {
  true
}

@test "the lamp turns [verifies: lighthouse:FR-2, lighthouse:UC-1]" {
  false
}

@test "the fog horn sounds [verifies: lighthouse:FR-3]" {
  skip "no fog tonight"
}

@test "the keeper logs the night" {
  true
}
