/* Archives the catalogue image staging folder for the nightly backup run. */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(void)
{
    if (setgid(0) != 0 || setuid(0) != 0) {
        perror("catalogue-backup");
        return 1;
    }
    puts("[catalogue-backup] archiving the image staging folder");
    return system("tar -czf /var/backups/catalogue-images.tgz -C /var/www/html uploads");
}
