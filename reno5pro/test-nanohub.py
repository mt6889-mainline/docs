#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the actual NanoHub decoder and IIO reads against mock events."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def function(source, name):
    start = source.rfind('\n', 0, source.index(name + '(')) + 1
    opening = source.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


HARNESS = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
typedef uint64_t u64;
typedef int32_t s32;
#define ARRAY_SIZE(a) ((int)(sizeof(a) / sizeof(*(a))))
#define TYPE_LIGHT 5
#define IIO_CHAN_INFO_RAW 0
#define IIO_CHAN_INFO_SCALE 1
#define IIO_VAL_INT 10
#define IIO_VAL_INT_PLUS_MICRO 11
enum { IIO_ACCEL, IIO_ANGL_VEL, IIO_MAGN, IIO_LIGHT, IIO_INTENSITY };
#define IIO_MOD_X 1
#define IIO_MOD_LIGHT_RED 10
#define guard(type) (void)
#define time_after_eq(a, b) ((long)((a) - (b)) >= 0)
static unsigned long jiffies = 1000;
static uint32_t get_unaligned_le32(const u8 *p) {
 return (uint32_t)p[0] | ((uint32_t)p[1]<<8) | ((uint32_t)p[2]<<16) | ((uint32_t)p[3]<<24);
}
static u64 get_unaligned_le64(const u8 *p) {
 return get_unaligned_le32(p) | ((u64)get_unaligned_le32(p+4)<<32);
}
static void put32(u8 *p, uint32_t v) { for (int i=0;i<4;i++) p[i]=v>>(8*i); }
static void put64(u8 *p, u64 v) { put32(p,v); put32(p+4,v>>32); }
@SAMPLE@
@DECODE@
struct mt6885_hub { int lock; struct mt6885_sample samples[6]; };
struct iio_dev { struct mt6885_hub *hub; };
struct iio_chan_spec { int type, address, modified, channel2, channel; };
#define iio_priv(d) ((d)->hub)
static int requests, request_error;
static int mt6885_sample_once(struct mt6885_hub *hub, u8 type) {
 u8 event[44]={0}; requests++;
 if (request_error) return request_error;
 put64(event+4,hub->samples[type].timestamp+1);
 for (int i=0;i<4;i++) put32(event+12+4*i,(i+1)*111);
 assert(mt6885_decode(&hub->samples[type],event));
 hub->samples[type].expires=jiffies+100; return 0;
}
@READ@
int main(void) {
 unsigned int checks=0; u8 event[44]={0};
 const uint32_t values[]={0,0xffffffff,0x80000000,0x7fffffff};
 struct mt6885_sample sample={0};
 for (unsigned int round=0;round<100;round++) {
  put64(event+4,0x100000000ULL+round);
  for (int i=0;i<4;i++) put32(event+12+4*i,values[(i+round)%4]);
  assert(mt6885_decode(&sample,event)); checks++;
  for (int i=0;i<4;i++) { assert((uint32_t)sample.values[i]==values[(i+round)%4]); checks++; }
  struct mt6885_sample before=sample;
  assert(!mt6885_decode(&sample,event)); checks++;
  assert(!memcmp(&sample,&before,sizeof(sample))); checks++;
  for (int flag=1;flag<256;flag++) {
   event[1]=flag; put64(event+4,sample.timestamp+1);
   assert(!mt6885_decode(&sample,event));
   assert(!memcmp(&sample,&before,sizeof(sample))); checks+=2;
  }
  event[1]=0;
 }
 struct mt6885_hub hub={0}; struct iio_dev dev={.hub=&hub};
 struct iio_chan_spec chan={.type=IIO_INTENSITY,.address=TYPE_LIGHT,.modified=1};
 int val=-1,val2=-1;
 for (int repeat=0;repeat<20;repeat++) {
  for (int i=0;i<4;i++) {
   chan.channel=i; chan.channel2=IIO_MOD_LIGHT_RED+i;
   assert(mt6885_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==IIO_VAL_INT);
   assert(val==(i+1)*111); checks+=2;
  }
  assert(requests==repeat+1); checks++;
  chan.type=IIO_LIGHT; chan.modified=0;
  assert(mt6885_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==IIO_VAL_INT);
  assert(val==111 && requests==repeat+1); checks+=2;
  chan.type=IIO_INTENSITY; chan.modified=1; jiffies+=101;
 }
 assert(mt6885_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_SCALE)==-EINVAL); checks++;
 assert(mt6885_read_raw(&dev,&chan,&val,&val2,99)==-EINVAL); checks++;
 request_error=-ETIMEDOUT;
 assert(mt6885_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==-ETIMEDOUT); checks++;
 printf("PASS %u actual NanoHub decoder and IIO colour/cache/failure assertions\n",checks);
 return 0;
}
'''


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', type=Path, default=root / 'linux-7.4')
    parser.add_argument('--cc', default='cc')
    parser.add_argument('--sanitize', action='store_true')
    parser.add_argument('--revision', help='read a historical kernel source for reproduction')
    args = parser.parse_args()
    relative = 'drivers/iio/common/mt6885-nanohub/nanohub.c'
    source = (subprocess.check_output(
        ['git', '-C', str(args.kernel), 'show', args.revision + ':' + relative], text=True)
        if args.revision else (args.kernel / relative).read_text())
    start = source.index('struct mt6885_sample {')
    sample = source[start:source.index('};', start) + 2]
    test = (HARNESS.replace('@SAMPLE@', sample)
            .replace('@DECODE@', function(source, 'mt6885_decode'))
            .replace('@READ@', function(source, 'mt6885_read_raw')))
    work = root / '.work/power-sensors/tmp'
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='nanohub-', dir=work) as directory:
        src, binary = Path(directory) / 'test.c', Path(directory) / 'test'
        src.write_text(test)
        flags = ['-fsanitize=address,undefined', '-fno-omit-frame-pointer'] if args.sanitize else []
        subprocess.run([args.cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        *flags, str(src), '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    main()
