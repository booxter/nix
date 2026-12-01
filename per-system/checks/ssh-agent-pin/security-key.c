/* Use OpenSSH's own software security key for enrollment and signatures. */
#define SK_DUMMY_INTEGRATE
#define ssh_sk_sign dummy_sign
#include "regress/misc/sk-dummy/sk-dummy.c"
#undef ssh_sk_sign

#include <unistd.h>

int
ssh_sk_sign(uint32_t alg, const uint8_t *data, size_t datalen,
    const char *application, const uint8_t *key_handle, size_t key_handle_len,
    uint8_t flags, const char *pin, struct sk_option **options,
    struct sk_sign_response **response)
{
	FILE *events = fopen("device-events", "a");
	if (events == NULL)
		return SSH_SK_ERR_GENERAL;
	fputs(pin == NULL ? "without PIN\n" : "with PIN\n", events);
	fclose(events);

	if (access("default-device", F_OK) == 0) {
		if (options != NULL && options[0] != NULL)
			return SSH_SK_ERR_DEVICE_NOT_FOUND;
	} else if (options == NULL || options[0] == NULL ||
	    strcmp(options[0]->name, "device") != 0 ||
	    strcmp(options[0]->value, "dock") != 0) {
		return SSH_SK_ERR_DEVICE_NOT_FOUND;
	}
	if (pin == NULL || strcmp(pin, "123456") != 0)
		return SSH_SK_ERR_PIN_REQUIRED;

	/* A signature completes only after askpass has shown the touch prompt. */
	for (int i = 0; i < 500; i++) {
		if (access("touched", F_OK) == 0)
			return dummy_sign(alg, data, datalen, application, key_handle,
			    key_handle_len, flags, pin, options, response);
		usleep(10000);
	}
	return SSH_SK_ERR_GENERAL;
}
