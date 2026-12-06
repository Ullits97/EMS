<?php
// Remove plugin options when the plugin is deleted from wp-admin.
if (!defined('WP_UNINSTALL_PLUGIN')) {
    exit;
}
delete_option('bess_calc_api_base');
delete_option('bess_calc_default_tenant');
