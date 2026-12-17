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


def run_scoped_a11y_audit(page, report, checks, state, theme='default'):
    version = assert_audit_dependency()
    target = SCOPES[state]
    assert page.locator(target).is_visible(), f'Audit target must be open and visible: {target}'
    if not page.evaluate('!!window.axe?.run'):
        page.add_script_tag(path=str(AXE_DIR / 'axe.min.js'))
    # Wait for theme colour interpolation to settle; don't audit a single
    # intermediate frame while foreground and background may change separately.
    page.evaluate("""async selector => {
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      await frame();
      await frame();
      const scope = document.querySelector(selector);
      const related = animation => {
        const target = animation.effect?.target;
        return target && (scope.contains(target) || target.contains(scope));
      };
      const transitions = document.getAnimations({subtree:true})
        .filter(animation => animation instanceof CSSTransition && related(animation));
      if (transitions.length) {
        let deadline;
        try {
          await Promise.race([
            Promise.allSettled(transitions.map(animation => animation.finished)),
            new Promise((_, reject) => {
              deadline = setTimeout(() => reject(Error('Scoped theme transitions did not settle')), 2000);
            })
          ]);
        } finally { clearTimeout(deadline); }
      }
    }""", target)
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
