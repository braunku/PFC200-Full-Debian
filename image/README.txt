Debian 13 for the WAGO PFC200 G2, 750-8212 only.
Edit pfc200.conf before the first start to set hostname and IP addresses.
Do not add barebox, uImage or custom_setup.sh files to this partition: the
bootloader would act on them.
