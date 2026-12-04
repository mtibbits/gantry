# Orchard requirements

A fictional site's requirements, written in Gantry's requirements format.
Every name and fact here is made up.

## Use cases

- UC-1: A grower sees which rows need water today. {needs: [SR-1]}

## System requirements

- SR-1: The system knows each row's soil moisture.

## Functional requirements

- FR-1: A sensor's reading is stored against its row with its time. {refines: SR-1}
- FR-2: The day's dry rows are listed, driest first.

## Quality attributes

- QA-1: A reading reaches its row within five minutes.

## Constraints

- CON-1: The sensors run on batteries for a whole season.
