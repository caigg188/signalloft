import { beijingDate } from './quota.js';
import { icons } from './lucide.js';
import { brandImage } from './brands.js';
import { nameOf } from './regions.js';

// Dotted world outline derived from Natural Earth 1:110m land (public domain).
const mapPath =
  'M516 1h.01M521 1h.01M526 1h.01M531 1h.01M536 1h.01M541 1h.01M546 1h.01M551 1h.01M556 1h.01M561 1h.01M566 1h.01M6 6h.01M106 6h.01M111 6h.01M116 6h.01M491 6h.01M496 6h.01M501 6h.01M506 6h.01M526 6h.01M531 6h.01M536 6h.01M541 6h.01M546 6h.01M556 6h.01M561 6h.01M566 6h.01M126 11h.01M131 11h.01M481 11h.01M486 11h.01M491 11h.01M516 11h.01M521 11h.01M526 11h.01M531 11h.01M546 11h.01M551 11h.01M556 11h.01M561 11h.01M566 11h.01M36 16h.01M41 16h.01M46 16h.01M111 16h.01M121 16h.01M126 16h.01M131 16h.01M136 16h.01M141 16h.01M146 16h.01M151 16h.01M211 16h.01M216 16h.01M436 16h.01M446 16h.01M451 16h.01M461 16h.01M476 16h.01M481 16h.01M486 16h.01M501 16h.01M21 21h.01M26 21h.01M96 21h.01M101 21h.01M106 21h.01M111 21h.01M116 21h.01M121 21h.01M126 21h.01M131 21h.01M136 21h.01M141 21h.01M146 21h.01M431 21h.01M436 21h.01M441 21h.01M496 21h.01M501 21h.01M16 26h.01M21 26h.01M56 26h.01M66 26h.01M71 26h.01M76 26h.01M81 26h.01M86 26h.01M91 26h.01M96 26h.01M101 26h.01M106 26h.01M111 26h.01M116 26h.01M121 26h.01M126 26h.01M131 26h.01M136 26h.01M141 26h.01M146 26h.01M151 26h.01M156 26h.01M161 26h.01M166 26h.01M171 26h.01M176 26h.01M181 26h.01M186 26h.01M196 26h.01M216 26h.01M221 26h.01M226 26h.01M231 26h.01M426 26h.01M431 26h.01M441 26h.01M446 26h.01M451 26h.01M456 26h.01M461 26h.01M466 26h.01M486 26h.01M506 26h.01M511 26h.01M516 26h.01M521 26h.01M526 26h.01M531 26h.01M536 26h.01M36 31h.01M41 31h.01M51 31h.01M56 31h.01M61 31h.01M66 31h.01M71 31h.01M76 31h.01M81 31h.01M86 31h.01M91 31h.01M96 31h.01M101 31h.01M106 31h.01M111 31h.01M116 31h.01M121 31h.01M126 31h.01M131 31h.01M136 31h.01M141 31h.01M146 31h.01M151 31h.01M156 31h.01M161 31h.01M166 31h.01M171 31h.01M176 31h.01M181 31h.01M186 31h.01M191 31h.01M196 31h.01M201 31h.01M206 31h.01M211 31h.01M216 31h.01M221 31h.01M226 31h.01M231 31h.01M236 31h.01M241 31h.01M246 31h.01M251 31h.01M256 31h.01M261 31h.01M266 31h.01M281 31h.01M286 31h.01M291 31h.01M296 31h.01M341 31h.01M346 31h.01M351 31h.01M356 31h.01M361 31h.01M366 31h.01M371 31h.01M376 31h.01M381 31h.01M386 31h.01M391 31h.01M406 31h.01M411 31h.01M416 31h.01M421 31h.01M426 31h.01M431 31h.01M446 31h.01M451 31h.01M456 31h.01M461 31h.01M466 31h.01M471 31h.01M476 31h.01M486 31h.01M496 31h.01M501 31h.01M516 31h.01M521 31h.01M536 31h.01M541 31h.01M546 31h.01M551 31h.01M1 36h.01M11 36h.01M16 36h.01M21 36h.01M26 36h.01M31 36h.01M36 36h.01M41 36h.01M46 36h.01M51 36h.01M56 36h.01M61 36h.01M66 36h.01M71 36h.01M76 36h.01M81 36h.01M86 36h.01M91 36h.01M96 36h.01M101 36h.01M106 36h.01M111 36h.01M116 36h.01M121 36h.01M126 36h.01M131 36h.01M136 36h.01M141 36h.01M146 36h.01M151 36h.01M156 36h.01M161 36h.01M166 36h.01M171 36h.01M176 36h.01M181 36h.01M186 36h.01M191 36h.01M196 36h.01M201 36h.01M206 36h.01M211 36h.01M216 36h.01M221 36h.01M226 36h.01M231 36h.01M236 36h.01M241 36h.01M246 36h.01M251 36h.01M256 36h.01M261 36h.01M266 36h.01M271 36h.01M276 36h.01M281 36h.01M286 36h.01M291 36h.01M296 36h.01M301 36h.01M306 36h.01M311 36h.01M341 36h.01M346 36h.01M351 36h.01M356 36h.01M361 36h.01M366 36h.01M371 36h.01M376 36h.01M381 36h.01M386 36h.01M391 36h.01M396 36h.01M401 36h.01M406 36h.01M411 36h.01M416 36h.01M421 36h.01M426 36h.01M431 36h.01M436 36h.01M441 36h.01M446 36h.01M451 36h.01M456 36h.01M461 36h.01M466 36h.01M471 36h.01M476 36h.01M481 36h.01M486 36h.01M491 36h.01M496 36h.01M501 36h.01M506 36h.01M511 36h.01M516 36h.01M521 36h.01M536 36h.01M546 36h.01M551 36h.01M556 36h.01M561 36h.01M1 41h.01M6 41h.01M11 41h.01M16 41h.01M21 41h.01M26 41h.01M31 41h.01M36 41h.01M41 41h.01M46 41h.01M51 41h.01M56 41h.01M61 41h.01M66 41h.01M71 41h.01M76 41h.01M81 41h.01M86 41h.01M91 41h.01M96 41h.01M101 41h.01M106 41h.01M111 41h.01M116 41h.01M121 41h.01M126 41h.01M131 41h.01M136 41h.01M141 41h.01M146 41h.01M151 41h.01M156 41h.01M161 41h.01M166 41h.01M171 41h.01M176 41h.01M181 41h.01M186 41h.01M191 41h.01M196 41h.01M201 41h.01M206 41h.01M211 41h.01M216 41h.01M221 41h.01M226 41h.01M231 41h.01M236 41h.01M241 41h.01M246 41h.01M251 41h.01M256 41h.01M261 41h.01M266 41h.01M271 41h.01M276 41h.01M281 41h.01M286 41h.01M291 41h.01M296 41h.01M301 41h.01M316 41h.01M336 41h.01M341 41h.01M346 41h.01M351 41h.01M356 41h.01M361 41h.01M366 41h.01M371 41h.01M376 41h.01M381 41h.01M386 41h.01M391 41h.01M396 41h.01M401 41h.01M406 41h.01M411 41h.01M416 41h.01M421 41h.01M426 41h.01M431 41h.01M436 41h.01M441 41h.01M446 41h.01M451 41h.01M456 41h.01M461 41h.01M466 41h.01M471 41h.01M476 41h.01M481 41h.01M486 41h.01M491 41h.01M496 41h.01M501 41h.01M506 41h.01M516 41h.01M531 41h.01M536 41h.01M541 41h.01M546 41h.01M551 41h.01M1 46h.01M6 46h.01M11 46h.01M16 46h.01M21 46h.01M26 46h.01M31 46h.01M36 46h.01M41 46h.01M46 46h.01M51 46h.01M56 46h.01M61 46h.01M66 46h.01M71 46h.01M76 46h.01M81 46h.01M86 46h.01M91 46h.01M96 46h.01M101 46h.01M106 46h.01M111 46h.01M116 46h.01M121 46h.01M126 46h.01M131 46h.01M136 46h.01M141 46h.01M146 46h.01M151 46h.01M156 46h.01M161 46h.01M166 46h.01M171 46h.01M176 46h.01M181 46h.01M186 46h.01M191 46h.01M196 46h.01M201 46h.01M206 46h.01M211 46h.01M216 46h.01M221 46h.01M226 46h.01M231 46h.01M236 46h.01M241 46h.01M246 46h.01M251 46h.01M256 46h.01M261 46h.01M266 46h.01M271 46h.01M276 46h.01M281 46h.01M286 46h.01M291 46h.01M296 46h.01M326 46h.01M341 46h.01M346 46h.01M351 46h.01M356 46h.01M361 46h.01M366 46h.01M371 46h.01M376 46h.01M381 46h.01M386 46h.01M391 46h.01M396 46h.01M401 46h.01M406 46h.01M411 46h.01M416 46h.01M421 46h.01M426 46h.01M431 46h.01M436 46h.01M441 46h.01M446 46h.01M451 46h.01M456 46h.01M461 46h.01M466 46h.01M471 46h.01M476 46h.01M481 46h.01M486 46h.01M491 46h.01M496 46h.01M501 46h.01M551 46h.01M1 51h.01M6 51h.01M11 51h.01M16 51h.01M21 51h.01M26 51h.01M31 51h.01M36 51h.01M41 51h.01M46 51h.01M51 51h.01M56 51h.01M61 51h.01M66 51h.01M71 51h.01M76 51h.01M81 51h.01M86 51h.01M91 51h.01M96 51h.01M101 51h.01M106 51h.01M111 51h.01M116 51h.01M121 51h.01M126 51h.01M131 51h.01M136 51h.01M141 51h.01M146 51h.01M151 51h.01M156 51h.01M161 51h.01M166 51h.01M171 51h.01M176 51h.01M181 51h.01M186 51h.01M191 51h.01M196 51h.01M201 51h.01M206 51h.01M211 51h.01M216 51h.01M221 51h.01M226 51h.01M231 51h.01M236 51h.01M241 51h.01M246 51h.01M266 51h.01M271 51h.01M276 51h.01M281 51h.01M336 51h.01M341 51h.01M346 51h.01M351 51h.01M356 51h.01M361 51h.01M371 51h.01M381 51h.01M386 51h.01M391 51h.01M396 51h.01M401 51h.01M406 51h.01M411 51h.01M416 51h.01M421 51h.01M426 51h.01M431 51h.01M436 51h.01M441 51h.01M446 51h.01M451 51h.01M456 51h.01M461 51h.01M466 51h.01M471 51h.01M476 51h.01M481 51h.01M486 51h.01M491 51h.01M536 51h.01M541 51h.01M546 51h.01M1 56h.01M6 56h.01M11 56h.01M16 56h.01M21 56h.01M26 56h.01M31 56h.01M36 56h.01M41 56h.01M46 56h.01M51 56h.01M56 56h.01M61 56h.01M66 56h.01M71 56h.01M76 56h.01M81 56h.01M86 56h.01M91 56h.01M96 56h.01M101 56h.01M106 56h.01M111 56h.01M116 56h.01M121 56h.01M126 56h.01M131 56h.01M136 56h.01M141 56h.01M146 56h.01M151 56h.01M156 56h.01M161 56h.01M166 56h.01M171 56h.01M176 56h.01M181 56h.01M186 56h.01M191 56h.01M196 56h.01M201 56h.01M206 56h.01M211 56h.01M216 56h.01M256 56h.01M261 56h.01M356 56h.01M361 56h.01M401 56h.01M406 56h.01M411 56h.01M416 56h.01M421 56h.01M426 56h.01M431 56h.01M436 56h.01M441 56h.01M446 56h.01M451 56h.01M456 56h.01M461 56h.01M466 56h.01M471 56h.01M476 56h.01M481 56h.01M486 56h.01M491 56h.01M496 56h.01M531 56h.01M536 56h.01M541 56h.01M546 56h.01M551 56h.01M561 56h.01M1 61h.01M6 61h.01M11 61h.01M16 61h.01M21 61h.01M26 61h.01M31 61h.01M36 61h.01M41 61h.01M46 61h.01M51 61h.01M56 61h.01M61 61h.01M66 61h.01M71 61h.01M76 61h.01M81 61h.01M86 61h.01M91 61h.01M96 61h.01M101 61h.01M106 61h.01M111 61h.01M116 61h.01M121 61h.01M126 61h.01M131 61h.01M136 61h.01M141 61h.01M146 61h.01M151 61h.01M156 61h.01M161 61h.01M166 61h.01M171 61h.01M176 61h.01M181 61h.01M186 61h.01M191 61h.01M196 61h.01M201 61h.01M206 61h.01M251 61h.01M256 61h.01M261 61h.01M351 61h.01M411 61h.01M416 61h.01M421 61h.01M426 61h.01M431 61h.01M436 61h.01M441 61h.01M446 61h.01M451 61h.01M456 61h.01M461 61h.01M466 61h.01M471 61h.01M476 61h.01M481 61h.01M486 61h.01M491 61h.01M496 61h.01M501 61h.01M506 61h.01M536 61h.01M541 61h.01M546 61h.01M551 61h.01M556 61h.01M561 61h.01M566 61h.01M1 66h.01M6 66h.01M11 66h.01M16 66h.01M21 66h.01M26 66h.01M31 66h.01M36 66h.01M41 66h.01M46 66h.01M51 66h.01M56 66h.01M61 66h.01M66 66h.01M71 66h.01M76 66h.01M81 66h.01M86 66h.01M91 66h.01M96 66h.01M101 66h.01M106 66h.01M111 66h.01M116 66h.01M121 66h.01M126 66h.01M131 66h.01M136 66h.01M141 66h.01M146 66h.01M151 66h.01M156 66h.01M161 66h.01M166 66h.01M171 66h.01M176 66h.01M181 66h.01M186 66h.01M191 66h.01M196 66h.01M201 66h.01M251 66h.01M256 66h.01M416 66h.01M421 66h.01M426 66h.01M431 66h.01M436 66h.01M441 66h.01M446 66h.01M451 66h.01M456 66h.01M461 66h.01M466 66h.01M471 66h.01M476 66h.01M481 66h.01M486 66h.01M491 66h.01M496 66h.01M501 66h.01M506 66h.01M511 66h.01M516 66h.01M531 66h.01M536 66h.01M541 66h.01M546 66h.01M551 66h.01M556 66h.01M561 66h.01M566 66h.01M1 71h.01M6 71h.01M11 71h.01M16 71h.01M21 71h.01M26 71h.01M31 71h.01M36 71h.01M41 71h.01M46 71h.01M51 71h.01M56 71h.01M61 71h.01M66 71h.01M71 71h.01M76 71h.01M81 71h.01M86 71h.01M91 71h.01M96 71h.01M101 71h.01M106 71h.01M111 71h.01M116 71h.01M121 71h.01M126 71h.01M131 71h.01M136 71h.01M141 71h.01M146 71h.01M151 71h.01M156 71h.01M161 71h.01M166 71h.01M171 71h.01M176 71h.01M181 71h.01M186 71h.01M191 71h.01M196 71h.01M201 71h.01M206 71h.01M211 71h.01M251 71h.01M421 71h.01M426 71h.01M431 71h.01M436 71h.01M441 71h.01M446 71h.01M451 71h.01M456 71h.01M461 71h.01M466 71h.01M471 71h.01M476 71h.01M481 71h.01M486 71h.01M491 71h.01M496 71h.01M501 71h.01M506 71h.01M511 71h.01M516 71h.01M521 71h.01M531 71h.01M536 71h.01M541 71h.01M546 71h.01M551 71h.01M556 71h.01M561 71h.01M566 71h.01M1 76h.01M6 76h.01M11 76h.01M16 76h.01M21 76h.01M26 76h.01M31 76h.01M36 76h.01M41 76h.01M46 76h.01M51 76h.01M56 76h.01M61 76h.01M66 76h.01M71 76h.01M76 76h.01M81 76h.01M86 76h.01M91 76h.01M96 76h.01M101 76h.01M106 76h.01M111 76h.01M116 76h.01M121 76h.01M126 76h.01M131 76h.01M136 76h.01M141 76h.01M146 76h.01M151 76h.01M156 76h.01M161 76h.01M166 76h.01M171 76h.01M176 76h.01M181 76h.01M186 76h.01M191 76h.01M196 76h.01M201 76h.01M206 76h.01M211 76h.01M221 76h.01M421 76h.01M426 76h.01M431 76h.01M436 76h.01M441 76h.01M446 76h.01M451 76h.01M456 76h.01M461 76h.01M466 76h.01M471 76h.01M476 76h.01M481 76h.01M486 76h.01M491 76h.01M496 76h.01M501 76h.01M506 76h.01M511 76h.01M516 76h.01M521 76h.01M526 76h.01M531 76h.01M536 76h.01M541 76h.01M546 76h.01M551 76h.01M556 76h.01M1 81h.01M6 81h.01M11 81h.01M16 81h.01M21 81h.01M26 81h.01M31 81h.01M36 81h.01M41 81h.01M46 81h.01M51 81h.01M56 81h.01M61 81h.01M66 81h.01M71 81h.01M76 81h.01M81 81h.01M86 81h.01M91 81h.01M96 81h.01M101 81h.01M106 81h.01M111 81h.01M116 81h.01M121 81h.01M126 81h.01M131 81h.01M136 81h.01M141 81h.01M146 81h.01M151 81h.01M156 81h.01M161 81h.01M166 81h.01M171 81h.01M176 81h.01M181 81h.01M186 81h.01M191 81h.01M196 81h.01M201 81h.01M206 81h.01M211 81h.01M436 81h.01M441 81h.01M446 81h.01M451 81h.01M456 81h.01M461 81h.01M466 81h.01M471 81h.01M476 81h.01M481 81h.01M486 81h.01M491 81h.01M496 81h.01M501 81h.01M506 81h.01M511 81h.01M516 81h.01M521 81h.01M526 81h.01M531 81h.01M536 81h.01M541 81h.01M546 81h.01M551 81h.01M556 81h.01M1 86h.01M6 86h.01M11 86h.01M16 86h.01M21 86h.01M26 86h.01M31 86h.01M36 86h.01M41 86h.01M46 86h.01M51 86h.01M56 86h.01M61 86h.01M66 86h.01M71 86h.01M76 86h.01M81 86h.01M86 86h.01M91 86h.01M96 86h.01M101 86h.01M106 86h.01M111 86h.01M116 86h.01M121 86h.01M126 86h.01M131 86h.01M136 86h.01M141 86h.01M146 86h.01M151 86h.01M156 86h.01M161 86h.01M166 86h.01M171 86h.01M176 86h.01M181 86h.01M186 86h.01M191 86h.01M196 86h.01M201 86h.01M206 86h.01M431 86h.01M436 86h.01M441 86h.01M446 86h.01M451 86h.01M456 86h.01M461 86h.01M466 86h.01M471 86h.01M476 86h.01M481 86h.01M486 86h.01M491 86h.01M496 86h.01M501 86h.01M506 86h.01M511 86h.01M516 86h.01M521 86h.01M526 86h.01M531 86h.01M536 86h.01M541 86h.01M546 86h.01M551 86h.01M556 86h.01M561 86h.01M566 86h.01M1 91h.01M6 91h.01M11 91h.01M16 91h.01M21 91h.01M26 91h.01M31 91h.01M36 91h.01M41 91h.01M46 91h.01M51 91h.01M56 91h.01M61 91h.01M66 91h.01M71 91h.01M76 91h.01M81 91h.01M86 91h.01M91 91h.01M96 91h.01M101 91h.01M106 91h.01M111 91h.01M116 91h.01M121 91h.01M126 91h.01M131 91h.01M136 91h.01M141 91h.01M146 91h.01M151 91h.01M156 91h.01M161 91h.01M166 91h.01M171 91h.01M176 91h.01M181 91h.01M186 91h.01M191 91h.01M196 91h.01M201 91h.01M216 91h.01M221 91h.01M431 91h.01M436 91h.01M441 91h.01M446 91h.01M451 91h.01M456 91h.01M461 91h.01M466 91h.01M471 91h.01M476 91h.01M481 91h.01M486 91h.01M491 91h.01M496 91h.01M501 91h.01M506 91h.01M511 91h.01M516 91h.01M521 91h.01M526 91h.01M531 91h.01M536 91h.01M541 91h.01M546 91h.01M1 96h.01M6 96h.01M11 96h.01M16 96h.01M21 96h.01M26 96h.01M31 96h.01M36 96h.01M41 96h.01M46 96h.01M51 96h.01M56 96h.01M61 96h.01M66 96h.01M71 96h.01M76 96h.01M81 96h.01M86 96h.01M91 96h.01M96 96h.01M101 96h.01M106 96h.01M111 96h.01M116 96h.01M121 96h.01M126 96h.01M131 96h.01M136 96h.01M141 96h.01M146 96h.01M151 96h.01M156 96h.01M161 96h.01M166 96h.01M171 96h.01M176 96h.01M181 96h.01M186 96h.01M431 96h.01M436 96h.01M441 96h.01M446 96h.01M451 96h.01M456 96h.01M461 96h.01M466 96h.01M471 96h.01M476 96h.01M481 96h.01M486 96h.01M491 96h.01M496 96h.01M501 96h.01M506 96h.01M511 96h.01M516 96h.01M521 96h.01M526 96h.01M531 96h.01M536 96h.01M541 96h.01M1 101h.01M6 101h.01M11 101h.01M16 101h.01M21 101h.01M26 101h.01M31 101h.01M36 101h.01M41 101h.01M46 101h.01M51 101h.01M56 101h.01M61 101h.01M66 101h.01M71 101h.01M76 101h.01M81 101h.01M86 101h.01M91 101h.01M96 101h.01M101 101h.01M106 101h.01M111 101h.01M116 101h.01M121 101h.01M126 101h.01M131 101h.01M136 101h.01M141 101h.01M146 101h.01M151 101h.01M156 101h.01M161 101h.01M171 101h.01M181 101h.01M216 101h.01M431 101h.01M436 101h.01M441 101h.01M446 101h.01M451 101h.01M456 101h.01M461 101h.01M466 101h.01M471 101h.01M476 101h.01M481 101h.01M486 101h.01M491 101h.01M496 101h.01M501 101h.01M506 101h.01M511 101h.01M516 101h.01M521 101h.01M526 101h.01M531 101h.01M536 101h.01M1 106h.01M6 106h.01M11 106h.01M16 106h.01M21 106h.01M26 106h.01M31 106h.01M36 106h.01M41 106h.01M46 106h.01M51 106h.01M56 106h.01M61 106h.01M66 106h.01M71 106h.01M76 106h.01M81 106h.01M86 106h.01M91 106h.01M96 106h.01M101 106h.01M106 106h.01M111 106h.01M116 106h.01M121 106h.01M126 106h.01M131 106h.01M136 106h.01M141 106h.01M146 106h.01M151 106h.01M156 106h.01M161 106h.01M166 106h.01M171 106h.01M186 106h.01M206 106h.01M211 106h.01M436 106h.01M441 106h.01M446 106h.01M451 106h.01M456 106h.01M461 106h.01M466 106h.01M471 106h.01M476 106h.01M481 106h.01M486 106h.01M491 106h.01M496 106h.01M501 106h.01M506 106h.01M511 106h.01M516 106h.01M521 106h.01M526 106h.01M531 106h.01M1 111h.01M6 111h.01M11 111h.01M16 111h.01M21 111h.01M26 111h.01M31 111h.01M36 111h.01M41 111h.01M46 111h.01M51 111h.01M56 111h.01M61 111h.01M66 111h.01M71 111h.01M76 111h.01M81 111h.01M86 111h.01M91 111h.01M96 111h.01M101 111h.01M106 111h.01M111 111h.01M116 111h.01M121 111h.01M126 111h.01M131 111h.01M136 111h.01M141 111h.01M146 111h.01M151 111h.01M156 111h.01M161 111h.01M166 111h.01M196 111h.01M201 111h.01M206 111h.01M436 111h.01M441 111h.01M446 111h.01M451 111h.01M456 111h.01M461 111h.01M466 111h.01M471 111h.01M476 111h.01M481 111h.01M486 111h.01M491 111h.01M496 111h.01M501 111h.01M506 111h.01M511 111h.01M516 111h.01M521 111h.01M526 111h.01M531 111h.01M1 116h.01M6 116h.01M11 116h.01M16 116h.01M21 116h.01M26 116h.01M31 116h.01M36 116h.01M41 116h.01M46 116h.01M51 116h.01M56 116h.01M61 116h.01M66 116h.01M71 116h.01M76 116h.01M81 116h.01M86 116h.01M91 116h.01M96 116h.01M101 116h.01M106 116h.01M111 116h.01M116 116h.01M121 116h.01M126 116h.01M131 116h.01M136 116h.01M141 116h.01M146 116h.01M151 116h.01M156 116h.01M161 116h.01M166 116h.01M191 116h.01M446 116h.01M451 116h.01M456 116h.01M461 116h.01M466 116h.01M471 116h.01M476 116h.01M481 116h.01M486 116h.01M491 116h.01M496 116h.01M501 116h.01M506 116h.01M511 116h.01M516 116h.01M521 116h.01M1 121h.01M6 121h.01M11 121h.01M16 121h.01M21 121h.01M26 121h.01M31 121h.01M36 121h.01M41 121h.01M46 121h.01M51 121h.01M56 121h.01M61 121h.01M66 121h.01M71 121h.01M76 121h.01M81 121h.01M86 121h.01M91 121h.01M96 121h.01M101 121h.01M106 121h.01M111 121h.01M116 121h.01M121 121h.01M126 121h.01M131 121h.01M136 121h.01M141 121h.01M146 121h.01M151 121h.01M156 121h.01M161 121h.01M166 121h.01M171 121h.01M446 121h.01M456 121h.01M461 121h.01M466 121h.01M471 121h.01M476 121h.01M481 121h.01M486 121h.01M491 121h.01M496 121h.01M501 121h.01M506 121h.01M511 121h.01M516 121h.01M521 121h.01M1 126h.01M6 126h.01M16 126h.01M21 126h.01M26 126h.01M31 126h.01M36 126h.01M41 126h.01M46 126h.01M51 126h.01M56 126h.01M61 126h.01M66 126h.01M71 126h.01M76 126h.01M81 126h.01M86 126h.01M91 126h.01M96 126h.01M101 126h.01M106 126h.01M111 126h.01M116 126h.01M121 126h.01M126 126h.01M131 126h.01M136 126h.01M141 126h.01M146 126h.01M151 126h.01M156 126h.01M161 126h.01M166 126h.01M171 126h.01M451 126h.01M456 126h.01M461 126h.01M466 126h.01M471 126h.01M476 126h.01M481 126h.01M486 126h.01M521 126h.01M1 131h.01M6 131h.01M11 131h.01M31 131h.01M36 131h.01M41 131h.01M46 131h.01M51 131h.01M56 131h.01M61 131h.01M66 131h.01M71 131h.01M76 131h.01M81 131h.01M86 131h.01M91 131h.01M96 131h.01M101 131h.01M106 131h.01M111 131h.01M116 131h.01M121 131h.01M126 131h.01M131 131h.01M136 131h.01M141 131h.01M146 131h.01M151 131h.01M156 131h.01M161 131h.01M166 131h.01M456 131h.01M461 131h.01M466 131h.01M471 131h.01M476 131h.01M481 131h.01M486 131h.01M526 131h.01M1 136h.01M6 136h.01M11 136h.01M16 136h.01M21 136h.01M26 136h.01M51 136h.01M56 136h.01M61 136h.01M66 136h.01M71 136h.01M76 136h.01M81 136h.01M86 136h.01M91 136h.01M96 136h.01M101 136h.01M106 136h.01M111 136h.01M116 136h.01M121 136h.01M126 136h.01M131 136h.01M136 136h.01M141 136h.01M146 136h.01M151 136h.01M156 136h.01M161 136h.01M171 136h.01M466 136h.01M471 136h.01M476 136h.01M481 136h.01M486 136h.01M1 141h.01M6 141h.01M11 141h.01M16 141h.01M21 141h.01M26 141h.01M31 141h.01M56 141h.01M61 141h.01M66 141h.01M71 141h.01M76 141h.01M81 141h.01M86 141h.01M91 141h.01M96 141h.01M106 141h.01M111 141h.01M116 141h.01M121 141h.01M126 141h.01M131 141h.01M136 141h.01M141 141h.01M146 141h.01M471 141h.01M476 141h.01M481 141h.01M486 141h.01M531 141h.01M1 146h.01M6 146h.01M11 146h.01M16 146h.01M21 146h.01M26 146h.01M66 146h.01M71 146h.01M76 146h.01M81 146h.01M86 146h.01M111 146h.01M116 146h.01M121 146h.01M126 146h.01M131 146h.01M136 146h.01M146 146h.01M471 146h.01M476 146h.01M481 146h.01M486 146h.01M506 146h.01M546 146h.01M1 151h.01M6 151h.01M11 151h.01M16 151h.01M21 151h.01M66 151h.01M71 151h.01M76 151h.01M81 151h.01M111 151h.01M116 151h.01M121 151h.01M126 151h.01M131 151h.01M136 151h.01M171 151h.01M481 151h.01M486 151h.01M491 151h.01M496 151h.01M501 151h.01M506 151h.01M1 156h.01M6 156h.01M11 156h.01M66 156h.01M71 156h.01M76 156h.01M121 156h.01M126 156h.01M131 156h.01M136 156h.01M141 156h.01M171 156h.01M501 156h.01M506 156h.01M511 156h.01M516 156h.01M71 161h.01M76 161h.01M121 161h.01M126 161h.01M131 161h.01M136 161h.01M141 161h.01M171 161h.01M176 161h.01M511 161h.01M516 161h.01M6 166h.01M11 166h.01M71 166h.01M76 166h.01M121 166h.01M131 166h.01M136 166h.01M141 166h.01M516 166h.01M541 166h.01M546 166h.01M551 166h.01M1 171h.01M6 171h.01M11 171h.01M81 171h.01M121 171h.01M181 171h.01M521 171h.01M526 171h.01M531 171h.01M536 171h.01M541 171h.01M546 171h.01M551 171h.01M556 171h.01M561 171h.01M566 171h.01M1 176h.01M6 176h.01M81 176h.01M126 176h.01M161 176h.01M536 176h.01M541 176h.01M546 176h.01M551 176h.01M556 176h.01M561 176h.01M566 176h.01M1 181h.01M6 181h.01M116 181h.01M126 181h.01M156 181h.01M161 181h.01M536 181h.01M541 181h.01M546 181h.01M551 181h.01M556 181h.01M561 181h.01M566 181h.01M1 186h.01M121 186h.01M131 186h.01M151 186h.01M156 186h.01M161 186h.01M531 186h.01M536 186h.01M541 186h.01M546 186h.01M551 186h.01M556 186h.01M561 186h.01M566 186h.01M126 191h.01M131 191h.01M146 191h.01M151 191h.01M156 191h.01M161 191h.01M526 191h.01M531 191h.01M536 191h.01M541 191h.01M546 191h.01M551 191h.01M556 191h.01M561 191h.01M566 191h.01M126 196h.01M131 196h.01M146 196h.01M151 196h.01M156 196h.01M171 196h.01M206 196h.01M211 196h.01M526 196h.01M531 196h.01M536 196h.01M541 196h.01M546 196h.01M551 196h.01M556 196h.01M561 196h.01M566 196h.01M131 201h.01M136 201h.01M206 201h.01M211 201h.01M216 201h.01M221 201h.01M526 201h.01M531 201h.01M536 201h.01M541 201h.01M546 201h.01M551 201h.01M556 201h.01M561 201h.01M566 201h.01M136 206h.01M141 206h.01M211 206h.01M216 206h.01M221 206h.01M226 206h.01M526 206h.01M531 206h.01M536 206h.01M541 206h.01M546 206h.01M551 206h.01M556 206h.01M561 206h.01M566 206h.01M171 211h.01M181 211h.01M216 211h.01M231 211h.01M531 211h.01M536 211h.01M541 211h.01M546 211h.01M551 211h.01M556 211h.01M561 211h.01M566 211h.01M536 216h.01M541 216h.01M546 216h.01M551 216h.01M556 216h.01M561 216h.01M566 216h.01M191 221h.01M196 221h.01M201 221h.01M536 221h.01M541 221h.01M546 221h.01M551 221h.01M556 221h.01M561 221h.01M566 221h.01M6 226h.01M11 226h.01M181 226h.01M186 226h.01M191 226h.01M196 226h.01M201 226h.01M221 226h.01M541 226h.01M546 226h.01M551 226h.01M556 226h.01M561 226h.01M566 226h.01M1 231h.01M6 231h.01M176 231h.01M181 231h.01M186 231h.01M191 231h.01M196 231h.01M201 231h.01M206 231h.01M211 231h.01M216 231h.01M221 231h.01M226 231h.01M546 231h.01M551 231h.01M556 231h.01M561 231h.01M566 231h.01M1 236h.01M6 236h.01M171 236h.01M176 236h.01M181 236h.01M186 236h.01M191 236h.01M196 236h.01M201 236h.01M206 236h.01M211 236h.01M216 236h.01M221 236h.01M226 236h.01M551 236h.01M556 236h.01M561 236h.01M566 236h.01M1 241h.01M6 241h.01M161 241h.01M166 241h.01M171 241h.01M176 241h.01M181 241h.01M186 241h.01M191 241h.01M196 241h.01M201 241h.01M206 241h.01M211 241h.01M216 241h.01M221 241h.01M226 241h.01M231 241h.01M271 241h.01M551 241h.01M556 241h.01M561 241h.01M566 241h.01M1 246h.01M156 246h.01M161 246h.01M166 246h.01M171 246h.01M176 246h.01M181 246h.01M186 246h.01M191 246h.01M196 246h.01M201 246h.01M206 246h.01M211 246h.01M216 246h.01M221 246h.01M226 246h.01M231 246h.01M236 246h.01M551 246h.01M556 246h.01M561 246h.01M566 246h.01M156 251h.01M161 251h.01M166 251h.01M171 251h.01M176 251h.01M181 251h.01M186 251h.01M191 251h.01M196 251h.01M201 251h.01M206 251h.01M211 251h.01M216 251h.01M221 251h.01M226 251h.01M231 251h.01M236 251h.01M241 251h.01M551 251h.01M556 251h.01M561 251h.01M566 251h.01M156 256h.01M161 256h.01M166 256h.01M171 256h.01M176 256h.01M181 256h.01M186 256h.01M191 256h.01M196 256h.01M201 256h.01M206 256h.01M211 256h.01M216 256h.01M221 256h.01M226 256h.01M231 256h.01M236 256h.01M241 256h.01M551 256h.01M556 256h.01M561 256h.01M566 256h.01M161 261h.01M166 261h.01M171 261h.01M176 261h.01M181 261h.01M186 261h.01M191 261h.01M196 261h.01M201 261h.01M206 261h.01M211 261h.01M216 261h.01M221 261h.01M226 261h.01M231 261h.01M236 261h.01M241 261h.01M546 261h.01M551 261h.01M556 261h.01M561 261h.01M566 261h.01M161 266h.01M166 266h.01M171 266h.01M176 266h.01M201 266h.01M206 266h.01M211 266h.01M216 266h.01M221 266h.01M226 266h.01M231 266h.01M236 266h.01M546 266h.01M551 266h.01M556 266h.01M561 266h.01M566 266h.01M161 271h.01M211 271h.01M216 271h.01M221 271h.01M226 271h.01M231 271h.01M236 271h.01M546 271h.01M551 271h.01M556 271h.01M561 271h.01M566 271h.01M216 276h.01M221 276h.01M226 276h.01M231 276h.01M291 276h.01M546 276h.01M551 276h.01M556 276h.01M561 276h.01M566 276h.01M291 281h.01M296 281h.01M546 281h.01M551 281h.01M556 281h.01M561 281h.01M566 281h.01M226 286h.01M231 286h.01M286 286h.01M291 286h.01M541 286h.01M546 286h.01M551 286h.01M556 286h.01M281 291h.01M286 291h.01M546 291h.01M551 291h.01M556 291h.01M276 296h.01M281 296h.01M541 296h.01M546 296h.01M551 296h.01M541 301h.01M546 301h.01M551 301h.01M556 301h.01M541 306h.01M546 306h.01M551 306h.01';
const coords = {
  US: [489, 116],
  SG: [132, 186],
  HK: [155, 146],
  TW: [175, 141],
  JP: [204, 105],
  KR: [182, 101],
  DE: [30, 69],
  GB: [15, 64],
  CA: [475, 70],
  AU: [205, 230],
  IN: [97, 148],
  FR: [24, 83],
};
function ic(id, w = 17) {
  if (id === 'apple' || id === 'google') return brandImage(id, w);
  const drawing = Object.hasOwn(icons, id) ? icons[id] : icons.question;
  return `<svg aria-hidden="true" width="${w}" height="${w}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">${drawing}</svg>`;
}
const brand = `<div class="brand" title="SignalLoft · 观澜"><img width="36" height="36" src="/static/brand/signal.svg" alt="">SignalLoft</div>`;
export function iconError({ target }) {
  if (target.matches?.('.flag img, img.brandIcon')) {
    target.outerHTML = I('globe', target.width || 16);
  }
}

export const withoutFlag = (name) => name.replace(/[🇦-🇿]{2}/gu, '').trim();

function flag(code) {
  const name = nameOf(code);
  const image = name
    ? `<img src="/static/icons/flags/${code}.svg" alt="${h(name)}" draggable="false">`
    : I('globe', 16);
  return `<i class="flag" title="${h(name || '地区未确认')}">${image}</i>`;
}
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const sky = '#2455e6',
  sea = '#10a993',
  ochre = '#d68b28';
const pages = {
  home: '网络概览',
  usage: '用量统计',
  nodes: '节点列表',
  report: 'IP 质量报告',
  exits: '代理出口',
  diagnostics: '网络诊断',
  subscriptions: '订阅与规则',
};
const I = (i, n) => ic(i, n || 17);
const ico = (icon, c = sky) => `<span class="ico" style="--tint:${c}">${I(icon, 18)}</span>`;
const point = (c = '#0caa7f') => `<i class="dot" style="--c:${c}"></i>`;
const online = (s = '已开启') => `<span class="online">${point()}${s}</span>`;
const chip = (s, c = 'cool') => `<span class="chip ${c}">${s}</span>`;
const link = (t, v) => `<a class="link" href="#${v}">${t}${I('next', 14)}</a>`;
const btn = (t, v, icon = 'pulse', cl = 'primary') =>
  `<button class="btn ${cl}" data-act="${v}">${I(icon, 16)}${t}</button>`;
const title = (t, r = '') => `<div class="ch"><h2>${t}</h2>${r}</div>`;
const fill = (r, c = sky) => `<div class="bar"><b style="width:${percent(r)}%;background:${c}"></b></div>`;
const pair = (t, r, i = '') => `<div class="kv"><span>${i ? I(i, 16) : ''}${t}</span><div>${r}</div></div>`;
const pairs = (arr) => arr.map((a) => pair(...a)).join('');
const panel = (name, body, side = '', cl = '') =>
  `<section class="card ${cl}">${title(name, side)}${body}</section>`;
const srcName = (s, i = 0) =>
  `<span class="srcName">${point(s.color)}${h(s.label)}${i ? `<small>${h(s.nodes)} 个节点</small>` : ''}</span>`;
const number = (n, t) => `<span class="num">${n}<small>${t}</small></span>`;
const iconlink = (i, label, doit) =>
  `<button class="iconlink" data-act="${doit}" aria-label="${h(label)}" title="${h(label)}">${I(i, 17)}</button>`;
const escape = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function h(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => escape[c]);
}
const text = (v) => (v == null || v === '' ? '—' : h(v));
const percent = (v) => (Number.isFinite(v) ? Math.min(100, Math.max(0, v)) : 0);
function stamp(v, short = false) {
  if (!v) return '—';
  const d = new Date(v);
  if (Number.isNaN(+d)) return '—';
  return (short ? '' : d.toLocaleDateString('sv-SE').slice(5) + ' ') + d.toTimeString().slice(0, 5);
}
const ms = (n) => (Number.isFinite(n) ? `<span class="ms">${n}<small> ms</small></span>` : '—');
const gb = (n) => (Number.isFinite(n) ? +(n / 1024 ** 3).toFixed(2) : '—');
// A positive balance must not round down to "0 GiB" in the dashboard.
export function quotaGiB(bytes) {
  const amount = gb(bytes);
  return bytes > 0 && amount === 0 ? '&lt;0.01' : amount;
}
export function remainingPercent({ kind, remaining, total }) {
  if (kind === 'manual' || !Number.isFinite(total) || total <= 0 || !Number.isFinite(remaining)) return null;
  return percent(100 * remaining / total);
}
const readable = (t) => t?.replace(/^[^\p{L}\d]+/u, '') || '—';
const palette = [sky, sea, '#7959ce', '#e8a04d', '#48546a', '#168fc6'];
export const regionGroups = new Map([
  ['香港', 'HK'], ['日本', 'JP'], ['美国', 'US'], ['新加坡', 'SG'], ['台湾', 'TW'],
]);
const regions = [...regionGroups.keys(), '其他'];
const vm = {
  view: 'home',
  status: null,
  net: null,
  traffic: { items: [] },
  nodes: [],
  sources: [],
  ipRecords: new Map(),
  exits: new Map(),
  ipHistory: new Map(),
  ipColumns: ['gpt', 'claude', 'gemini', 'router', 'netflix', 'tg'],
  ipCollapse: false,
  ipSelected: new Set(),
  ipOrder: [],
  ipBatch: null,
  ipFocus: null,
  ipJob: null,
  probes: new Map(),
  latencyPending: new Set(),
  diagnoses: { web: [], dns: [] },
  siteDiagnostics: null,
  diagnosticRun: null,
  retesting: new Set(),
  focus: 0,
  chart: 0,
  samples: [],
  batch: null,
  loading: new Set(),
};
export function mixedPort() {
  const port = vm.status?.clash?.mixed_port;
  if (port === undefined) return '7897';
  return Number.isInteger(port) && port > 0 && port <= 65535 ? String(port) : '（端口配置无效）';
}
const pageTitle = (r = '', l = '') =>
  `<div class="pageTitle"><div class="name"><h1>${pages[vm.view]}</h1>${l}</div><div class="actions">${r}</div></div>`;
const shortStamp = () =>
  `<span class="stamp">${vm.status.check.last_at ? 'Google 专项 ' + stamp(vm.status.check.last_at) : 'Google 专项尚未检测'}</span>`;
function ring(r, color, size = 69, unit = '%') {
  return `<svg width="${size}" height="${size}" viewBox="0 0 86 86" class="ring"><circle cx="43" cy="43" r="36" fill="none" stroke="#edf1f7" stroke-width="7"/><circle cx="43" cy="43" r="36" fill="none" stroke="${color}" stroke-width="7" stroke-dasharray="${percent(r) * 2.262} 230" transform="rotate(-90 43 43)"/><text x="43" y="48.5" font-weight="650" text-anchor="middle" fill="#17233b" font-size="17">${r == null ? '—' : h(r) + unit}</text></svg>`;
}
const names = ['概览', '用量', '节点', 'IP 报告', '出口', '诊断', '订阅'];
const pageIcons = { home: 'home', usage: 'pie', nodes: 'nodes', report: 'shield', exits: 'routes', diagnostics: 'pulse', subscriptions: 'doc' };
function header() {
  const nav = Object.entries(pages)
    .map(
      ([k, v], i) =>
        `<a ${vm.view === k ? 'aria-current="page" class="active"' : ''} href="#${k}">${I(pageIcons[k], 16)}<span class="navLong">${k === 'report' ? 'IP 报告' : v}</span><span class="navShort">${names[i]}</span></a>`,
    )
    .join('');
  return `<a href="#home">${brand}</a><nav>${nav}</nav><div class="connection">${vm.net.connected ? online('Clash 已连接') : chip('Clash 未连接', 'warm')}${iconlink('refresh', '更新页面状态', 'reload')}<a class="settingsLink" aria-label="设置" title="设置" ${vm.view === 'settings' ? 'aria-current="page"' : ''} href="#settings">${I('gear', 20)}<span>设置</span></a></div>`;
}
function popup(name, body, style = '', subtitle = '') {
  const d = $('#dialog');
  d.className = style ? 'probeUI ' + style : '';
  const heading = `<h2 id="dialogTitle">${name}</h2>`;
  d.innerHTML =
    `<div class="ch${style ? ' dialogtitle' : ''}">${subtitle ? `<div>${heading}<p>${h(subtitle)}</p></div>` : heading}${iconlink('close', '关闭', 'close')}</div>` +
    body;
  if (!d.open) d.showModal();
  d.scrollTop = 0;
}
let timer;
function toast(t) {
  const el = $('#toast');
  el.textContent = t;
  el.classList.add('on');
  clearTimeout(timer);
  timer = setTimeout(() => el.classList.remove('on'), 3400);
}
async function api(path, body, timeout) {
  const headers = { 'X-SignalLoft-Token': $('meta[name=signalloft-token]').content };
  if (body) headers['Content-Type'] = 'application/json';
  let res;
  try {
    res = await fetch('/api/' + path, {
      headers,
      method: body ? 'POST' : 'GET',
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.timeout(timeout || (body ? 45000 : 14000)),
    });
  } catch {
    throw new Error('无法连接本机 SignalLoft，请稍后重试');
  }
  const data = await res.json();
  if (!res.ok || !data.ok) {
    const error = new Error(
      data.error || (res.status === 409 ? '操作正在进行' : '暂时无法读取，请重新加载页面'),
    );
    error.status = res.status;
    if (data.invalid_ref) error.invalidRef = data.invalid_ref;
    throw error;
  }
  return data;
}
function scenes() {
  const { ai, google } = vm.status;
  const split = google?.group && google.group !== ai.group;
  return [
    [ai.group, split ? 'AI' : 'AI / Google', 'spark', '#675de5'],
    ...(split ? [[google.group, 'Google', 'google', '#167f81']] : []),
    ['🚀 节点选择', '默认流量', 'globe', sky],
    ['📱 通讯 / 社交', '通讯 / 社交', 'msg', '#168fc6'],
    ['🎬 流媒体', '流媒体', 'film', '#db5866'],
    ['💻 开发 / 技术', '开发 / 技术', 'code', '#48546a'],
    ['🍎 Apple', 'Apple', 'apple', '#079e84'],
  ].map(([name, label, icon, color]) => ({ ...resolve(name), label, icon, color }));
}

function selectedRoutes(routes) {
  const { connected, mode, global_target } = vm.net;
  if (!connected) return [];
  if (mode === 'rule') return routes;
  if (mode === 'global' && global_target) return [{ target: global_target, label: '全局代理' }];
  return [];
}

function project() {
  const { net, status } = vm;
  vm.sources = status.sources.map((s, i) => {
    const { upload, download, total, expire } = s.usage || {};
    const used = Number.isFinite(upload) && Number.isFinite(download) ? upload + download : null;
    return {
      ...s,
      used,
      total,
      ratio: total > 0 && used != null ? Math.round((used / total) * 100) : null,
      color: palette[i % palette.length],
      expiry: expire > 0 ? beijingDate(expire * 1000) || '—' : '—',
      days: expire > 0 ? Math.ceil((expire * 1000 - Date.now()) / 86400000) : null,
    };
  });
  const latest = new Map();
  for (const r of [status.check, ...status.history]) {
    if (r.node && r.profile_version && r.profile_version === net.profile_version &&
        !r.reference_only && !latest.has(r.node)) latest.set(r.node, r);
  }
  const routes = scenes();
  const selected = selectedRoutes(routes);
  vm.nodes = net.nodes.map((n, id) => {
    const history = latest.get(n.name);
    const exit = vm.exits.get(n.node_ref);
    const saved = vm.ipRecords.get(n.node_ref);
    const changed = exit?.ip && saved?.report && exit.ip !== saved.report.ip;
    const record = changed && !saved.phase && !saved.options ? null : saved;
    const current = !exit?.ip || (exit.status === 'ok' && exit.ip === record?.report?.ip);
    const match = current ? record?.report : null;
    const ip = (record?.phase && record?.ip) || exit?.ip || match?.ip || record?.ip || history?.ip || '';
    const profile = exit?.ip === ip && exit.facts ? exit.facts : current ? record?.facts : null;
    const generated = n.source && n.name.startsWith(n.source + '-');
    const label = generated ? n.name.slice(n.source.length + 1) : n.name;
    const [first, protocol, ...rest] = label.split('|');
    // The published name remains the identifier. Only the generated prefix is a region.
    const title = generated && n.region === '待确认' && first === n.region ? '' : first;
    const display = [
      title,
      protocol?.toLowerCase() === n.protocol.toLowerCase() ? '' : protocol,
      ...rest.filter((t) => !/^x\d/i.test(t)),
    ]
      .filter(Boolean)
      .map((s) => n.country ? withoutFlag(s) : s)
      .filter(Boolean)
      .join(' ') || n.region || n.name;
    const results = vm.probes.get(n.name);
    const sample = results?.latency;
    const result =
      sample && (!n.measured || Date.parse(sample.checked_at) >= Date.parse(n.measured)) ? sample : null;
    return {
      ...n,
      id,
      display: n.region === '待确认' && display !== n.region ? '待确认 · ' + display : display,
      ip,
      at: match?.observation?.observed_at || (record?.ip && record.observation?.observed_at) || history?.last_at || history?.ts,
      ipRecord: record,
      measuredIP: !!(match || record?.ip || exit?.ip),
      exit, profile,
      match,
      type: profile?.usage || '',
      risk: record?.facts?.risk,
      delay: result ? result.delay : n.delay,
      probe: result,
      connectivity: results,
      // The default diagnostic target is independent of the routing mode.
      role: routes[0].target === n.name ? routes[0].label : '',
      scenes: n.loaded && !['DIRECT', 'REJECT'].includes(n.name)
        ? selected.filter((r) => r.target === n.name).map((r) => r.label)
        : [],
    };
  });
}
const resolve = (name) => vm.net.groups.find((g) => g.name === name) || { name, path: [], target: '' };
const nodeFor = (name) => vm.nodes.find((n) => n.name === name);
const shortNode = (name) => nodeFor(name)?.display || name || '未连接';
const modeName = () =>
  ({ rule: '规则模式', global: '全局模式', direct: '直连模式' })[vm.net.mode] || '模式未知';
function totals() {
  const known = vm.sources.filter((s) => remainingPercent(s) != null);
  const sum = (k) => (known.length ? quotaGiB(known.reduce((a, s) => a + s[k], 0)) : '—');
  return { remaining: sum('remaining'), total: sum('total'), partial: known.length !== vm.sources.length };
}
const last = (kind) => vm.diagnoses[kind]?.at(-1);
export {
  ic,brand,icons,
  vm,
  $,
  $$,
  h,
  text,
  api,
  popup,
  toast,
  project,
  header,
  ms,
  gb,
  number,
  percent,
  pages,
  sky,
  sea,
  ochre,
  palette,
  regions,
  stamp,
  shortStamp,
  readable,
  flag,
  I,
  ico,
  point,
  online,
  chip,
  link,
  btn,
  fill,
  pair,
  pairs,
  panel,
  srcName,
  iconlink,
  pageTitle,
  ring,
  mapPath,
  coords,
  scenes,
  resolve,
  nodeFor,
  shortNode,
  modeName,
  totals,
  last,
};
