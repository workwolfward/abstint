// 先赋值后读取：x 在每条路径上都已定义（must-defined），不应报任何检查。
int main(int y) {
  int x;
  x = y + 1;
  return x;
}
