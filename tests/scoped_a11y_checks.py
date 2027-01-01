# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in, local axe-core reporting for Assembly and three Review mod states."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AXE_DIR = ROOT / 'a11y' / 'node_modules' / 'axe-core'
SCOPES = {
    'assembly-inspector': '#viewport-materials',
    'review-mod': '#export-review-overlay',
}


def collect_scoped_audits(report):
    """Read exactly the expected reports, so a missing state fails the run."""
    audits, manual = [], []
    for state in ('assembly-inspector', 'review-mod', 'review-mod-links', 'review-mod-receipt'):
        for theme in ('dark', 'light'):
            path = report / f'axe-{state}-{theme}.json'
            audit = json.loads(path.read_text(encoding='utf-8'))
            assert f"{audit['state']}-{audit['theme']}" == f'{state}-{theme}', path
            audits.append(audit)
            for rule in audit['manualReview']:
                for node in rule['nodes']:
                    manual.append({'report': path.name, 'rule': rule['id'], **node})
    (report/'manual-review.json').write_text(json.dumps(manual, indent=2), encoding='utf-8')
    return audits


def assert_audit_dependency():
    version = json.loads((ROOT / 'a11y/package.json').read_text(encoding='utf-8'))['devDependencies']['axe-core']
    package = AXE_DIR / 'package.json'
    if not package.is_file() or json.loads(package.read_text(encoding='utf-8'))['version'] != version:
        raise SystemExit('Install the pinned audit engine: npm ci --prefix tests/a11y --ignore-scripts')
    return version


def wait_for_theme(page, target, theme):
    # The finished promise can outlive a completed CSS transition. A second
    # transition can also replace the first. Observe the live set each frame
    # so measurements use the requested theme after two quiet frames.
    page.evaluate("""async ([selector, theme]) => {
      const scope = document.querySelector(selector);
      if (!scope) throw Error('Missing audit scope');
      const active = animation => {
        if (!(animation instanceof CSSTransition)) return false;
        const target = animation.effect?.target;
        if (!target || !(scope.contains(target) || target.contains(scope))) return false;
        return animation.pending || !['finished', 'idle'].includes(animation.playState);
      };
      await new Promise(requestAnimationFrame);
      await new Promise(requestAnimationFrame);
      await new Promise((resolve, reject) => {
        let frame, quiet = 0;
        const deadline = setTimeout(() => {
          cancelAnimationFrame(frame);
          reject(Error('Scoped theme transitions did not settle'));
        }, 2000);
        const observe = () => {
          quiet = document.getAnimations().some(active) ? 0 : quiet + 1;
          if (quiet < 2) frame = requestAnimationFrame(observe);
          else { clearTimeout(deadline); resolve(); }
        };
        observe();
      });
      if (!scope.isConnected || scope !== document.querySelector(selector) ||
          (['dark', 'light'].includes(theme) && document.documentElement.dataset.theme !== theme)) {
        throw Error('Audit scope or theme changed before measurement');
      }
    }""", [target, theme.rsplit('-', 1)[-1]])
    assert page.locator(target).is_visible(), f'Audit target disappeared before measurement: {target}'


def run_scoped_a11y_audit(page, report, checks, state, theme='default'):
    version = assert_audit_dependency()
    target = SCOPES[state]
    assert page.locator(target).is_visible(), f'Audit target must be open and visible: {target}'
    if not page.evaluate('!!window.axe?.run'):
        page.add_script_tag(path=str(AXE_DIR / 'axe.min.js'))
    wait_for_theme(page, target, theme)
    audit = page.evaluate("""async selector => {
      const config = {
        runOnly: {type:'tag', values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']},
        resultTypes: ['violations','incomplete','passes']
      };
      const {violations,incomplete,passes} = await window.axe.run({include:[selector]}, config);
      const compact = findings => findings.map(rule => ({
        id:rule.id, impact:rule.impact, help:rule.help, helpUrl:rule.helpUrl,
        nodes:rule.nodes.map(node => ({
          target:node.target, impact:node.impact, followUp:node.failureSummary
        }))
      }));
      return {violations:compact(violations), manualReview:compact(incomplete), passedRules:passes.length};
    }""", target)
    path = report / f'axe-{state}-{theme}.json'
    path.write_text(json.dumps({'axe':version, 'state':state, 'selector':target, 'theme':theme, **audit}, indent=2),
                    encoding='utf-8')
    checks.append(f'Axe {state}, {theme}: {len(audit["violations"])} rule violation(s), '
                  f'{len(audit["manualReview"])} rule(s) need manual review; see {path.name}')
    return audit
