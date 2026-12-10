/* SUPERSEDED by swr_thresholds_v2.h — rev1 used analytic BAT15 fit without ngspice/vendor S4P; see report Rev2 */
/* Auto-generated expected ADS1118 codes — calibrate on hardware */
#pragma once
#include <stdint.h>
typedef struct { int16_t fwd; int16_t rev; } swr_codes_t;
typedef enum { SWR_NORMAL=0, SWR_WARN, SWR_HALT, SWR_OPEN, SWR_SHORT } swr_case_t;
/* [band 0=VHF,1=UHF][case] at 5W nominal */
static const swr_codes_t kSwrExpect_5W[2][5] = {
  {
    { 28616, 42 }, /* Normal */
    { 28616, 1278 }, /* Warning */
    { 28616, 15186 }, /* Halt */
    { 28616, 28758 }, /* Open */
    { 28616, 28758 }, /* Short */
  },
  {
    { 28616, 42 }, /* Normal */
    { 28616, 1278 }, /* Warning */
    { 28616, 15186 }, /* Halt */
    { 28616, 28758 }, /* Open */
    { 28616, 28758 }, /* Short */
  }
};
