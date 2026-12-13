"""Check the actual Python probe bytes with the production packed C ABI."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'misc'))
import game_button_probe as PROBE
import host_input_matrix as MATRIX
sys.path.pop(0)


class GameButtonProbeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cc'),'requires C compiler')
    def test_button_masks_do_not_overwrite_adjacent_float_fields(self):
        packets=[]
        with patch.object(MATRIX,'uptime',return_value=1.0):
            for source in (3,1):
                args=SimpleNamespace(pid=123,window=17,width=640,height=480,source=source)
                for sequence,mask in enumerate((1,0,1,0),1):
                    packets.append(PROBE.game_record(mask,sequence,args))
        code=r'''
#include <assert.h>
#include <stdio.h>
#include "macws_game_buttons.h"
int main(void) {
    MacWSInputRecord record;unsigned count=0;
    while (fread(&record,sizeof(record),1,stdin)==1) {
        assert(MacWSGameButtonRecordValid(&record));
        assert(record.magic==MACWS_INPUT_MAGIC && record.version==10);
        assert(record.buttons==(count%2==0 ? 1u : 0u));
        assert(record.altitude==0 && record.azimuth==0);
        assert(record.source==(count<4 ? 3 : 1));
        assert(record.sampleSequence==count%4+1);
        count++;
    }
    assert(count==8);return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory);(path/'decode.c').write_text(code)
            subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror',
                '-I'+str(ROOT/'include'),str(path/'decode.c'),'-o',str(path/'decode')],
                check=True,capture_output=True)
            subprocess.run([str(path/'decode')],input=b''.join(packets),check=True,capture_output=True)


if __name__=='__main__':unittest.main()
