<?php
// Smoke test for the WordPress plugin without WordPress: minimal stubs of
// the WP functions it uses, then assert shortcode output + escaping.
// Run: php integrations/wordpress/tests/shortcode_smoke.php  (exit 0 = pass)

define('ABSPATH', __DIR__);
$GLOBALS['__opts'] = array();
$GLOBALS['__enqueued'] = array();

function add_action() {}
function add_filter() {}
function add_shortcode() {}
function plugin_basename($f) { return basename($f); }
function get_option($k, $d = false) { return array_key_exists($k, $GLOBALS['__opts']) ? $GLOBALS['__opts'][$k] : $d; }
function esc_attr($s) { return htmlspecialchars((string) $s, ENT_QUOTES, 'UTF-8'); }
function esc_html($s) { return htmlspecialchars((string) $s, ENT_QUOTES, 'UTF-8'); }
function esc_url($s) { return htmlspecialchars((string) $s, ENT_QUOTES, 'UTF-8'); }
function esc_url_raw($s, $p = null) { return preg_match('#^https?://[^\s"<>]+$#', $s) ? $s : ''; }
function untrailingslashit($s) { return rtrim($s, '/\\'); }
function esc_html__($s) { return esc_html($s); }
function esc_attr__($s) { return esc_attr($s); }
function current_user_can() { return false; }
function absint($v) { return abs((int) $v); }
function add_query_arg($k, $v, $url) { return $url . (strpos($url, '?') === false ? '?' : '&') . rawurlencode($k) . '=' . rawurlencode($v); }
function wp_enqueue_script($h) { $GLOBALS['__enqueued'][] = $h; }
function shortcode_atts($defaults, $atts) {
    $out = array();
    foreach ($defaults as $k => $v) { $out[$k] = (is_array($atts) && array_key_exists($k, $atts)) ? $atts[$k] : $v; }
    return $out;
}

require __DIR__ . '/../bess-calc/bess-calc.php';

$fail = 0;
function check($name, $cond) {
    global $fail;
    echo ($cond ? "ok   " : "FAIL ") . $name . "\n";
    if (!$cond) { $fail++; }
}

// Not configured -> nothing for visitors.
check('unconfigured renders empty', bess_calc_shortcode(array()) === '');

$GLOBALS['__opts']['bess_calc_api_base'] = 'https://calc.example.dk/';
$GLOBALS['__opts']['bess_calc_default_tenant'] = 'demo';

$out = bess_calc_shortcode(array());
check('script default', $out === '<div data-bess-calc data-tenant="demo" data-api="https://calc.example.dk"></div>');
check('script enqueued', in_array('bess-calc-widget', $GLOBALS['__enqueued'], true));

$out = bess_calc_shortcode(array('tenant' => 'x"><script>alert(1)</script>'));
check('tenant attribute sanitized', strpos($out, '<script') === false && strpos($out, 'data-tenant="xscriptalert1script"') !== false);

$out = bess_calc_shortcode(array('tenant' => 'acme', 'method' => 'iframe', 'bg' => 'transparent', 'height' => '99999'));
check('iframe src', strpos($out, 'src="https://calc.example.dk/embed/acme?bg=transparent"') !== false);
check('iframe height clamped', strpos($out, 'height:5000px') !== false);
check('iframe resizer enqueued', in_array('bess-calc-iframe-resizer', $GLOBALS['__enqueued'], true));

check('api sanitize rejects js:', bess_calc_sanitize_api_base('javascript:alert(1)') === '');

exit($fail ? 1 : 0);
