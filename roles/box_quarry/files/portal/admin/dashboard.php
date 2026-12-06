<?php
session_start();
if (empty($_SESSION['admin'])) {
    header('Location: login.php');
    exit;
}

$license = trim((string) @file_get_contents('/etc/portal/license.key'));
$message = '';

if ($_SERVER['REQUEST_METHOD'] === 'POST' && isset($_FILES['image'])) {
    $file = $_FILES['image'];
    $name = basename((string) $file['name']);
    $ext = strtolower(pathinfo($name, PATHINFO_EXTENSION));
    $blocked = ['php', 'php2', 'php3', 'php4', 'php5', 'php6', 'php7', 'php8', 'phps', 'pht', 'phar', 'inc', 'htaccess'];

    if ($file['error'] !== UPLOAD_ERR_OK) {
        $message = 'Upload failed.';
    } elseif ($name === '' || in_array($ext, $blocked, true)) {
        $message = 'That file type is not allowed.';
    } elseif (strpos((string) $file['type'], 'image/') !== 0) {
        $message = 'Only images can be uploaded.';
    } elseif (move_uploaded_file($file['tmp_name'], __DIR__ . '/uploads/' . $name)) {
        $message = 'Saved as uploads/' . $name;
    } else {
        $message = 'Could not save the file.';
    }
}

$uploads = array_values(array_diff(scandir(__DIR__ . '/uploads') ?: [], ['.', '..']));
?>
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Portal administration</title>
  <link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<header>
  <h1>Portal administration</h1>
  <nav>Signed in as <?= htmlspecialchars($_SESSION['admin']) ?> <a href="logout.php">Sign out</a></nav>
</header>
<main>
  <h2>Licence</h2>
  <p>Portal licence key: <code><?= htmlspecialchars($license) ?></code></p>

  <h2>Product images</h2>
  <?php if ($message): ?><p class="notice"><?= htmlspecialchars($message) ?></p><?php endif; ?>
  <form method="post" enctype="multipart/form-data">
    <p><input type="file" name="image" accept="image/*"> <button type="submit">Upload</button></p>
  </form>
  <ul>
    <?php foreach ($uploads as $u): ?>
    <li><a href="uploads/<?= rawurlencode($u) ?>"><?= htmlspecialchars($u) ?></a></li>
    <?php endforeach; ?>
  </ul>
</main>
</body>
</html>
