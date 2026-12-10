"""Same-input QA must survive source rewrites without exporting player records."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.recommendation_pilot.material_reuse_inputs import pinned_inputs
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.bot import PUBLIC_FILES


class PinnedInputs(unittest.TestCase):
    def test_sealed_inputs_survive_source_rewrite_and_disappear_when_descriptors_close(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            state, songs, scratch = base/'state', base/'songs', base/'scratch'
            (state/'inputs').mkdir(parents=True); songs.mkdir(); scratch.mkdir()
            for name in PUBLIC_FILES:
                (songs/name).write_text('original-public')
            seed = base/'seed.gz'; seed.write_text('index')
            (state/'inputs/catalog.json').write_text(json.dumps(dict(structureIndex=str(seed))))
            archive = base/'accepted.json'; archive.write_text('{"private":"review"}')
            player = state/'inputs'/('player-'+digest('A')+'.json')
            descriptor = dict(playerId='A', acceptedPortfolio=str(archive))
            player.write_text(json.dumps(descriptor))
            current = {'songs': [{'score': 'private-pipe-only'}]}
            request = dict(player='A', root=str(state), songs=str(songs), current=current)
            with pinned_inputs(state, songs, [request], scratch) as requests:
                pinned = requests[0]
                self.assertIs(pinned['current'], current)
                path = Path(pinned['songs'])/'song_data.json'
                self.assertEqual(path.read_text(), 'original-public')
                (songs/'song_data.json').write_text('rewritten-public')
                player.write_text('{"playerId":"changed"}')
                # A separate interpreter reads the same anonymous file through /proc.
                value = subprocess.check_output([sys.executable, '-I', '-B', '-c',
                    'import pathlib,sys;print(pathlib.Path(sys.argv[1]).read_text())', str(path)], text=True)
                self.assertEqual(value.strip(), 'original-public')
                with self.assertRaises(OSError):
                    path.write_text('must not change')
                pinned_descriptor = json.loads((Path(pinned['root'])/'inputs'/player.name).read_text())
                self.assertEqual(pinned_descriptor['playerId'], 'A')
                self.assertEqual(Path(pinned_descriptor['acceptedPortfolio']).read_bytes(), archive.read_bytes())
                self.assertFalse(any(p.is_file() and not p.is_symlink() for p in scratch.rglob('*')))
            self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
