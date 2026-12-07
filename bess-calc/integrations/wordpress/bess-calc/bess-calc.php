<?php
/**
 * Plugin Name:       BESS Beregner
 * Description:       Indlejrer batteriberegneren (hjemmebatteri-økonomi) med kortkoden [bess_calc tenant="..."].
 * Version:           0.1.0
 * Requires at least: 5.8
 * Requires PHP:      7.4
 * License:           Proprietary
 * Text Domain:       bess-calc
 *
 * Code/comments English, admin/UI text Danish (project convention).
 */

if (!defined('ABSPATH')) {
    exit;
}

define('BESS_CALC_VERSION', '0.1.0');
define('BESS_CALC_OPTION_API', 'bess_calc_api_base');
define('BESS_CALC_OPTION_TENANT', 'bess_calc_default_tenant');

/** Keep only characters valid in a tenant id (mirrors the API's rule). */
function bess_calc_sanitize_tenant($value)
{
    $value = is_string($value) ? $value : '';
    return substr(preg_replace('/[^A-Za-z0-9_-]/', '', $value), 0, 64);
}

/** http(s) URL without trailing slash, or '' when invalid. */
function bess_calc_sanitize_api_base($value)
{
    $url = esc_url_raw(trim(is_string($value) ? $value : ''), array('http', 'https'));
    return untrailingslashit($url);
}

function bess_calc_api_base()
{
    return bess_calc_sanitize_api_base(get_option(BESS_CALC_OPTION_API, ''));
}

/* --- Scripts --------------------------------------------------------------- */

add_action('wp_enqueue_scripts', 'bess_calc_register_scripts');
function bess_calc_register_scripts()
{
    $api = bess_calc_api_base();
    if ($api === '') {
        return;
    }
    // Registered only; enqueued by the shortcode so pages without it load nothing.
    wp_register_script('bess-calc-widget', $api . '/widget.js', array(), BESS_CALC_VERSION, true);
    wp_register_script('bess-calc-iframe-resizer', $api . '/embed/iframe-resizer.js', array(), BESS_CALC_VERSION, true);
}

/* --- Shortcode ------------------------------------------------------------- */

add_shortcode('bess_calc', 'bess_calc_shortcode');
/**
 * [bess_calc tenant="demo" method="script|iframe" bg="transparent" height="900"]
 */
function bess_calc_shortcode($atts)
{
    $atts = shortcode_atts(
        array(
            'tenant' => get_option(BESS_CALC_OPTION_TENANT, 'demo'),
            'method' => 'script',
            'bg'     => '',
            'height' => '900',
        ),
        $atts,
        'bess_calc'
    );

    $api = bess_calc_api_base();
    $tenant = bess_calc_sanitize_tenant($atts['tenant']);
    if ($api === '' || $tenant === '') {
        if (current_user_can('manage_options')) {
            return '<p><em>' . esc_html__('BESS Beregner: angiv beregnerens adresse og tenant under Indstillinger → BESS Beregner.', 'bess-calc') . '</em></p>';
        }
        return '';
    }

    if ($atts['method'] === 'iframe') {
        $src = $api . '/embed/' . rawurlencode($tenant);
        if ($atts['bg'] === 'transparent') {
            $src = add_query_arg('bg', 'transparent', $src);
        }
        $height = max(200, min(5000, absint($atts['height'])));
        wp_enqueue_script('bess-calc-iframe-resizer');
        return sprintf(
            '<iframe src="%s" data-bess-calc-iframe title="%s" loading="lazy" style="width:100%%;height:%dpx;border:0"></iframe>',
            esc_url($src),
            esc_attr__('Batteriberegner', 'bess-calc'),
            $height
        );
    }

    wp_enqueue_script('bess-calc-widget');
    // data-bess-calc (not id="bess-calc") so several shortcodes per page work.
    return sprintf(
        '<div data-bess-calc data-tenant="%s" data-api="%s"></div>',
        esc_attr($tenant),
        esc_attr($api)
    );
}

/* --- Settings page --------------------------------------------------------- */

add_action('admin_init', 'bess_calc_register_settings');
function bess_calc_register_settings()
{
    register_setting('bess_calc', BESS_CALC_OPTION_API, array(
        'type'              => 'string',
        'sanitize_callback' => 'bess_calc_sanitize_api_base',
        'default'           => '',
    ));
    register_setting('bess_calc', BESS_CALC_OPTION_TENANT, array(
        'type'              => 'string',
        'sanitize_callback' => 'bess_calc_sanitize_tenant',
        'default'           => 'demo',
    ));

    add_settings_section('bess_calc_main', '', '__return_false', 'bess-calc');
    add_settings_field(BESS_CALC_OPTION_API, __('Beregnerens adresse (API)', 'bess-calc'), 'bess_calc_field_api', 'bess-calc', 'bess_calc_main', array('label_for' => BESS_CALC_OPTION_API));
    add_settings_field(BESS_CALC_OPTION_TENANT, __('Standard-tenant', 'bess-calc'), 'bess_calc_field_tenant', 'bess-calc', 'bess_calc_main', array('label_for' => BESS_CALC_OPTION_TENANT));
}

function bess_calc_field_api()
{
    printf(
        '<input type="url" class="regular-text code" id="%1$s" name="%1$s" value="%2$s" placeholder="https://beregner.example.dk" /><p class="description">%3$s</p>',
        esc_attr(BESS_CALC_OPTION_API),
        esc_attr(get_option(BESS_CALC_OPTION_API, '')),
        esc_html__('Adressen I har fået af leverandøren, uden / til sidst.', 'bess-calc')
    );
}

function bess_calc_field_tenant()
{
    printf(
        '<input type="text" class="regular-text" id="%1$s" name="%1$s" value="%2$s" /><p class="description">%3$s</p>',
        esc_attr(BESS_CALC_OPTION_TENANT),
        esc_attr(get_option(BESS_CALC_OPTION_TENANT, 'demo')),
        esc_html__('Bruges, når kortkoden ikke angiver tenant="…".', 'bess-calc')
    );
}

add_action('admin_menu', 'bess_calc_admin_menu');
function bess_calc_admin_menu()
{
    add_options_page(
        __('BESS Beregner', 'bess-calc'),
        __('BESS Beregner', 'bess-calc'),
        'manage_options',
        'bess-calc',
        'bess_calc_settings_page'
    );
}

function bess_calc_settings_page()
{
    if (!current_user_can('manage_options')) {
        return;
    }
    ?>
    <div class="wrap">
        <h1><?php echo esc_html(get_admin_page_title()); ?></h1>
        <form action="options.php" method="post">
            <?php
            settings_fields('bess_calc');
            do_settings_sections('bess-calc');
            submit_button(__('Gem indstillinger', 'bess-calc'));
            ?>
        </form>
        <h2><?php esc_html_e('Sådan bruger du den', 'bess-calc'); ?></h2>
        <p><?php esc_html_e('Indsæt kortkoden på en side eller i et indlæg:', 'bess-calc'); ?></p>
        <p><code>[bess_calc]</code> &nbsp; <code>[bess_calc tenant="demo"]</code> &nbsp; <code>[bess_calc method="iframe" bg="transparent"]</code></p>
    </div>
    <?php
}

add_filter('plugin_action_links_' . plugin_basename(__FILE__), 'bess_calc_action_links');
function bess_calc_action_links($links)
{
    $url = admin_url('options-general.php?page=bess-calc');
    array_unshift($links, '<a href="' . esc_url($url) . '">' . esc_html__('Indstillinger', 'bess-calc') . '</a>');
    return $links;
}
